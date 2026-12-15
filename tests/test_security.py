from querydeck.security import validate_read_only


def test_select_is_allowed() -> None:
    assert validate_read_only("select * from users") == (True, "")


def test_comments_before_select_are_allowed() -> None:
    assert validate_read_only("-- relatório\nSELECT 1") == (True, "")


def test_with_query_is_allowed() -> None:
    assert validate_read_only("WITH totals AS (SELECT 1) SELECT * FROM totals") == (True, "")


def test_update_is_blocked() -> None:
    allowed, message = validate_read_only("UPDATE users SET active = false")
    assert not allowed
    assert "UPDATE" in message


def test_multiple_statements_are_blocked() -> None:
    allowed, message = validate_read_only("SELECT 1; SELECT 2")
    assert not allowed
    assert "uma instrução" in message

