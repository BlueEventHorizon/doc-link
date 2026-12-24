"""移行ステップの一覧（DES-012 §1）。

並びは、実行する順である。管理状態を読むステップは、管理状態の配置の移行（`state-layout`）より後に置く。
ステップを足すときは、モジュールを作り、ここへ加える。
"""

from migrations import dlid_comments, state_layout

STEPS = (state_layout, dlid_comments)


def names() -> list[str]:
    return [step.NAME for step in STEPS]


def get(name: str):
    for step in STEPS:
        if step.NAME == name:
            return step
    raise KeyError(name)


def select(requested: list[str] | None) -> list:
    """行うステップを、実行する順で返す。指定が無いときは、必須のステップ。"""
    if not requested:
        return [step for step in STEPS if step.REQUIRED]
    unknown = [name for name in requested if name not in names()]
    if unknown:
        raise KeyError(", ".join(unknown))
    return [step for step in STEPS if step.NAME in requested or step.REQUIRED]
