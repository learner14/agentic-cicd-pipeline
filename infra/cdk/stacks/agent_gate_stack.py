from pathlib import Path

from aws_cdk import CfnOutput, CfnParameter, Duration, Stack
from aws_cdk import aws_apigateway as apigateway
from aws_cdk import aws_bedrock as bedrock
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from constructs import Construct


class AgentGateStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        api_key_value = CfnParameter(
            self,
            "AgentGatewayApiKeyValue",
            type="String",
            no_echo=True,
            description="API key value used by GitLab CI to call the /agent-gate endpoint",
        )

        agent_role = iam.Role(
            self,
            "BedrockAgentRole",
            assumed_by=iam.ServicePrincipal("bedrock.amazonaws.com"),
            description="Execution role for Bedrock Agent used by CI/CD POC",
        )
        agent_role.add_to_policy(
            iam.PolicyStatement(
                actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
                resources=["*"],
            )
        )

        agent = bedrock.CfnAgent(
            self,
            "CicdBedrockAgent",
            agent_name="cicd-poc-agent",
            foundation_model="us.amazon.nova-pro-v1:0",
            instruction=(
                "You are a CI/CD automation agent for a Python project. "
                "For task=quality_gate, return strict JSON with decision PASS or FAIL and a short reason. "
                "For task=generate_tests, return strict JSON with decision, reason, and tests array with path and content. "
                "For task=mr_review, return strict JSON with decision, reason, risk_score (0-100), "
                "risk_drivers (list of label+weight objects summing to risk_score), summary (what_changed, "
                "top_risk_factors, test_evidence, suggested_modifications, merge_recommendation), "
                "and inline_comments (list of path+line+body objects for critical findings only). "
                "Never include markdown, prose wrappers, or code fences."
            ),
            agent_resource_role_arn=agent_role.role_arn,
            idle_session_ttl_in_seconds=900,
            auto_prepare=True,
        )

        agent_alias = bedrock.CfnAgentAlias(
            self,
            "CicdBedrockAgentAlias",
            agent_alias_name="poc",
            agent_id=agent.attr_agent_id,
            description="Alias for CI/CD POC pipeline",
        )

        lambda_code_path = str(Path(__file__).resolve().parents[3] / "lambda")

        gate_fn = lambda_.Function(
            self,
            "AgentGateFunction",
            runtime=lambda_.Runtime.PYTHON_3_12,
            handler="bedrock_agent_handler.lambda_handler",
            code=lambda_.Code.from_asset(lambda_code_path),
            timeout=Duration.seconds(120),
            memory_size=512,
            environment={
                "BEDROCK_AGENT_ID": agent.attr_agent_id,
                "BEDROCK_AGENT_ALIAS_ID": agent_alias.attr_agent_alias_id,
            },
        )

        gate_fn.node.add_dependency(agent)
        gate_fn.node.add_dependency(agent_alias)

        gate_fn.add_to_role_policy(
            iam.PolicyStatement(
                actions=["bedrock:InvokeAgent", "bedrock-agent-runtime:InvokeAgent"],
                resources=["*"],
            )
        )

        api = apigateway.RestApi(
            self,
            "AgentGateApi",
            rest_api_name="agent-gate-api",
            description="GitLab CI gate API for Bedrock Agent decisions",
            deploy_options=apigateway.StageOptions(stage_name="prod"),
        )

        gate_resource = api.root.add_resource("agent-gate")
        gate_resource.add_method(
            "POST",
            apigateway.LambdaIntegration(gate_fn),
            api_key_required=True,
        )

        api_key = apigateway.ApiKey(
            self,
            "AgentGateApiKey",
            api_key_name="agent-gate-ci-key",
            value=api_key_value.value_as_string,
        )
        usage_plan = apigateway.UsagePlan(
            self,
            "AgentGateUsagePlan",
            name="agent-gate-usage-plan",
            api_stages=[
                apigateway.UsagePlanPerApiStage(
                    api=api,
                    stage=api.deployment_stage,
                )
            ],
        )
        usage_plan.add_api_key(api_key)

        CfnOutput(
            self,
            "AgentGatewayUrl",
            description="Use this URL as AGENT_GATEWAY_URL in GitLab CI variables",
            value=f"{api.url}agent-gate",
        )

        CfnOutput(
            self,
            "AgentGatewayAuthHeader",
            description="Header name for API key auth",
            value="x-api-key",
        )

        CfnOutput(
            self,
            "BedrockAgentId",
            description="Provisioned Bedrock Agent ID",
            value=agent.attr_agent_id,
        )

        CfnOutput(
            self,
            "BedrockAgentAliasId",
            description="Provisioned Bedrock Agent Alias ID",
            value=agent_alias.attr_agent_alias_id,
        )
