#!/usr/bin/env python3
import aws_cdk as cdk

from stacks.agent_gate_stack import AgentGateStack

app = cdk.App()
AgentGateStack(app, "AgentGateStack")
app.synth()
