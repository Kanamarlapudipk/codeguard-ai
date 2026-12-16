from __future__ import annotations

import re

from app.agents.base import AgentContext, BaseAgent
from app.agents.models import Finding, Severity


def finding(
    agent: str,
    category: str,
    title: str,
    description: str,
    line: int | None,
    severity: Severity,
    confidence: int,
    remediation: str,
) -> Finding:
    return Finding(
        agent_name=agent,
        category=category,
        title=title,
        description=description,
        line_number=line,
        severity=severity,
        confidence=confidence,
        remediation=remediation,
    )


class SecurityAgent(BaseAgent):
    name = "security"

    async def analyze(self, context: AgentContext) -> list[Finding]:
        results: list[Finding] = []
        patterns = [
            (
                "hardcoded-secret",
                r"(password|api[_-]?key|secret)\s*=\s*[\"'][^\"']+[\"']",
                "Hardcoded secret",
                Severity.critical,
                "Load secrets from environment variables.",
            ),
            (
                "sql-injection",
                r"(execute|raw)\s*\([^)]*(\+|f[\"'])",
                "Possible SQL injection",
                Severity.high,
                "Use parameterized queries.",
            ),
            (
                "unsafe-command",
                r"\bos\.(system|popen)\s*\(|subprocess\.(call|run|Popen)\s*\([^)]*shell\s*=\s*True",
                "Unsafe command execution",
                Severity.high,
                "Avoid shell=True and validate inputs.",
            ),
            (
                "unsafe-deserialization",
                r"(pickle\.loads|yaml\.load)\s*\(",
                "Unsafe deserialization",
                Severity.high,
                "Use safe deserializers and explicit schemas.",
            ),
        ]
        for line_no, line in enumerate(context.code.splitlines(), 1):
            for category, pattern, title, severity, remediation in patterns:
                if re.search(pattern, line, re.I):
                    results.append(
                        finding(
                            self.name,
                            category,
                            title,
                            "Potentially unsafe pattern detected.",
                            line_no,
                            severity,
                            85,
                            remediation,
                        )
                    )
        return results


class BugAgent(BaseAgent):
    name = "bug"

    async def analyze(self, context: AgentContext) -> list[Finding]:
        results: list[Finding] = []
        for line_no, line in enumerate(context.code.splitlines(), 1):
            if re.search(r"\bexcept\s*:\s*$", line):
                results.append(
                    finding(
                        self.name,
                        "exceptions",
                        "Bare exception handler",
                        "This can hide programming errors.",
                        line_no,
                        Severity.medium,
                        90,
                        "Catch a specific exception.",
                    )
                )
            if re.search(r"\b(None|undefined)\b", line, re.I) and "==" in line:
                results.append(
                    finding(
                        self.name,
                        "null-check",
                        "Potential incorrect null comparison",
                        "Review the null/undefined comparison.",
                        line_no,
                        Severity.medium,
                        60,
                        "Use the language's idiomatic null check.",
                    )
                )
        return results


class QualityAgent(BaseAgent):
    name = "quality"

    async def analyze(self, context: AgentContext) -> list[Finding]:
        results: list[Finding] = []
        for line_no, line in enumerate(context.code.splitlines(), 1):
            if len(line) > 100:
                results.append(
                    finding(
                        self.name,
                        "formatting",
                        "Long line",
                        "Line exceeds 100 characters.",
                        line_no,
                        Severity.low,
                        95,
                        "Wrap the line and improve readability.",
                    )
                )
        return results


class PerformanceAgent(BaseAgent):
    name = "performance"

    async def analyze(self, context: AgentContext) -> list[Finding]:
        results: list[Finding] = []
        for line_no, line in enumerate(context.code.splitlines(), 1):
            if re.search(r"\b(await\s+)?[A-Za-z_][\w.]*\([^)]*\)\b", line) and re.search(
                r"for\s+.*:", line
            ):
                results.append(
                    finding(
                        self.name,
                        "n-plus-one",
                        "Potential work in loop",
                        "A call inside a loop may cause repeated operations.",
                        line_no,
                        Severity.medium,
                        60,
                        "Batch operations or remove work from the loop.",
                    )
                )
        return results


class TestAgent(BaseAgent):
    name = "test"

    async def analyze(self, context: AgentContext) -> list[Finding]:
        if context.file_path and context.file_path.endswith((".py", ".ts", ".js")):
            if "test_" not in context.file_path and "/test" not in context.file_path:
                return [
                    finding(
                        self.name,
                        "coverage",
                        "Changed behavior may lack tests",
                        "No test file was supplied for this changed source.",
                        None,
                        Severity.low,
                        50,
                        "Add focused positive and edge-case tests.",
                    )
                ]
        return []


class DocumentationAgent(BaseAgent):
    name = "documentation"

    async def analyze(self, context: AgentContext) -> list[Finding]:
        results: list[Finding] = []
        for line_no, line in enumerate(context.code.splitlines(), 1):
            if re.search(
                r"^(async\s+def|def)\s+\w+\([^)]*\).*:$", line
            ) and not line.rstrip().endswith("->"):
                if len(line) > 120:
                    results.append(
                        finding(
                            self.name,
                            "docstring",
                            "Public function may need documentation",
                            "The function signature is complex and may need API documentation.",
                            line_no,
                            Severity.info,
                            40,
                            "Add a concise docstring describing inputs and behavior.",
                        )
                    )
        return results
