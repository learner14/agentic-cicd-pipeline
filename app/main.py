def add(a: int, b: int) -> int:
    return a + b


def main() -> None:
    print(add(2, 3))
    print(multiply(2, 3))

def multiply(a: int, b: int) -> int:
    return a * b

# create new function to calculate factorial of a number
def factorial(n: int) -> int:
    if n < 0:
        raise ValueError("Factorial is not defined for negative numbers")
    elif n == 0 or n == 1:
        return 1
    else:
        result = 1
        for i in range(2, n + 1):
            result *= i
        return result
    
# create new function to calculate power of a number
def power(base: int, exponent: int) -> int:
    return base ** exponent


def is_even(value: int) -> bool:
    return value % 2 == 0


# testing
def GetUserData(UserID):
    return {"user_name": "nitin"}

# create new function to reverse a string
def reverse_string(s: str) -> str:
    return s[::-1]

# create big function to calculate the nth Fibonacci number
def fibonacci(n: int) -> int:
    if n < 0:
        raise ValueError("Fibonacci is not defined for negative numbers")
    elif n == 0:
        return 0
    elif n == 1:
        return 1
    else:
        a, b = 0, 1
        for _ in range(2, n + 1):
            a, b = b, a + b
        return b
    


def process_order(data):
    # God function: does validation, calculation, formatting, logging all in one
    x = data
    if isinstance(x, dict):
        pass
    else:
        x = {"items": [], "customer": "unknown", "discount": 0}

    t = 0
    for i in range(len(x.get("items", []))):
        item = x["items"][i]
        p = item.get("price", 0)
        q = item.get("qty", 1)
        if p < 0:
            p = 0
        if q < 0:
            q = 0
        subtotal = p * q
        # apply tax
        if p > 100:
            tax = subtotal * 0.15
        elif p > 50:
            tax = subtotal * 0.10
        else:
            tax = subtotal * 0.05
        t = t + subtotal + tax

    # discount
    d = x.get("discount", 0)
    if d > 0:
        t = t - (t * d / 100)

    # format
    result = {}
    result["total"] = round(t, 2)
    result["customer"] = x.get("customer", "unknown")
    result["status"] = "ok"
    result["items_count"] = len(x.get("items", []))

    # log
    import sys
    print("Order processed: " + str(result["total"]), file=sys.stderr)

    return result


if __name__ == "__main__":
    main()
