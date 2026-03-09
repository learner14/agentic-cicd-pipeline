from app.main import add, multiply, main


def test_add() -> None:
    assert add(2, 3) == 5


def test_add_negative() -> None:
    assert add(-1, -2) == -3


def test_add_zero() -> None:
    assert add(0, 0) == 0


def test_multiply() -> None:
    assert multiply(2, 3) == 6


def test_multiply_by_zero() -> None:
    assert multiply(5, 0) == 0


def test_multiply_negative() -> None:
    assert multiply(-2, 3) == -6


def test_main(capsys) -> None:
    main()
    output = capsys.readouterr().out
    assert "5" in output
    assert "6" in output
