"""진입점 함수가 모듈 이름을 가리지 않는가.

2026-12-24 크롤이 통째로 죽었다. news_bot.main() 끝에 `import admin_overrides` 한 줄을 넣자 파이썬이 그 이름을
main 전체의 지역 변수로 보았고, 750줄 위의 첫 사용이 UnboundLocalError 를 냈다. main 을 실제로 돌리는 테스트가
없어 CI 는 초록이었다. 그래서 이름 규칙을 정적으로 잠근다.
"""
from __future__ import annotations

import ast
import builtins
import dis
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("news_bot.py", "daily_brief.py", "operational_alerts.py", "safety_pipeline.py", "safety_web.py")


def imported(nodes) -> dict[str, int]:
    """이름 → 함수 안에서 처음 import 되는 줄."""
    first: dict[str, int] = {}
    for node in nodes:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                name = alias.asname or alias.name.split(".")[0]
                first[name] = min(node.lineno, first.get(name, node.lineno))
    return first


class EntrypointNameTests(unittest.TestCase):
    def test_a_function_never_uses_a_name_before_its_own_import(self):
        for name in MODULES:
            tree = ast.parse((ROOT / name).read_text(encoding="utf-8"))
            for func in (n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
                local = imported(ast.walk(func))
                for node in ast.walk(func):
                    if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in local:
                        self.assertGreaterEqual(node.lineno, local[node.id],
                                                f"{name}:{node.lineno} {func.name} 이 {node.id} 를 import 전에 쓴다")

    def test_every_name_main_reads_exists(self):
        import news_bot  # noqa: PLC0415
        names = {i.argval for i in dis.get_instructions(news_bot.main) if i.opname == "LOAD_GLOBAL"}
        missing = sorted(n for n in names if not hasattr(news_bot, n) and not hasattr(builtins, n))
        self.assertEqual([], missing)


if __name__ == "__main__":
    unittest.main()
