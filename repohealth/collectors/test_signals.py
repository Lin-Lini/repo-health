"""Static test declarations, never a claim of execution, assertions or coverage."""
from __future__ import annotations

import ast
import re

SUPPORTED = {"Python", "JavaScript", "TypeScript", "Go", "Rust", "Java", "Kotlin", "C#", "PHP", "Ruby"}
# Strings are consumed before comments so a quoted // does not erase actual code.
LEXEMES = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|//[^\n]*|/\*[\s\S]*?\*/''')


def has_test_definition(text: str, language: str) -> bool | None:
    if language not in SUPPORTED:
        return None
    if language == "Python":
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError):
            return None
        return any(isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name.startswith("test_")
                   for n in ast.walk(tree))
    code = LEXEMES.sub(lambda m: '""' if m[0][0] in "\"'`" else "", text)
    patterns = {
        "JavaScript": r"\b(?:it|test)\s*(?:\.\s*(?:only|skip|todo))?\s*\(",
        "TypeScript": r"\b(?:it|test)\s*(?:\.\s*(?:only|skip|todo))?\s*\(",
        "Go": r"\bfunc\s+(?:Test|Fuzz)[A-Z_][\w]*\s*\(",
        "Rust": r"#\s*\[\s*(?:\w+::)?test\s*\]",
        "Java": r"@(?:\w+\.)*(?:Test|ParameterizedTest|RepeatedTest|TestFactory)\b",
        "Kotlin": r"@(?:\w+\.)*(?:Test|ParameterizedTest|RepeatedTest|TestFactory)\b",
        "C#": r"\[\s*(?:Test|TestMethod|Fact|Theory)(?:\s*\(|\s*\])",
        "PHP": r"\bfunction\s+test\w*\s*\(",
        "Ruby": r"\bdef\s+test_\w+|\bit\s+\"\"\s+do\b",
    }
    if language in {"PHP", "Ruby"}:
        code = re.sub(r"(?m)#.*$", "", code)
    return bool(re.search(patterns[language], code))
