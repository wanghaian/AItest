"""Static test quality signals. Candidate code is parsed, never imported or executed."""

import ast


class SecurityQualityScorer:
    @staticmethod
    def score(code: str) -> dict:
        checks = dict(
            syntax_valid=False,
            has_imports=False,
            has_security_assertions=False,
            has_malicious_payloads=False,
            has_boundary_checks=False,
        )
        try:
            tree = ast.parse(code)
        except (ValueError, SyntaxError):
            return {**checks, "score": 0, "usable": False}
        checks["syntax_valid"] = bool(code.strip())
        nodes = list(ast.walk(tree))
        checks["has_imports"] = any(
            isinstance(n, (ast.Import, ast.ImportFrom)) for n in nodes
        )
        checks["has_security_assertions"] = any(
            isinstance(n, ast.Assert)
            and not isinstance(n.test, ast.Constant)
            and any(
                isinstance(c, ast.Constant)
                and c.value in (400, 401, 403, 404, 409, 422, 429)
                or isinstance(c, (ast.NotEq, ast.NotIn))
                for c in ast.walk(n.test)
            )
            for n in nodes
        )
        checks["has_malicious_payloads"] = any(
            isinstance(n, ast.Name)
            and (
                n.id in ("payload", "invalid_input", "bad_value")
                or n.id.lower().endswith("payloads")
            )
            or isinstance(n, ast.arg)
            and n.arg in ("payload", "invalid_input", "bad_value")
            for n in nodes
        )
        checks["has_boundary_checks"] = sum(
            isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and n.name.startswith("test_")
            for n in nodes
        ) >= 3 or any(
            isinstance(n, ast.Attribute) and n.attr == "parametrize" for n in nodes
        )
        score = sum(checks.values())
        return {
            **checks,
            "score": score,
            "usable": score >= 4 and checks["has_security_assertions"],
        }
