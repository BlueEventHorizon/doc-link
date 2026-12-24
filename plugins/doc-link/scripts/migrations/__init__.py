"""プラグインに同梱する移行（DES-012 §1）。

移行は、移行ステップとして 1 つずつ、このパッケージの下に置く。ステップは次を持つ。

- `NAME`: ステップの識別名
- `SINCE`: ステップを導入した版（記録のため。要るかの判定には使わない）
- `REQUIRED`: 真なら、入口に名前を指定しなくても、要るときに行う。偽なら、`--step` で名前を指定したときだけ行う
- `NEEDS_TARGET`: 真なら、対象指定（`--key` と[Index 対象指定]）が要る。入口が、そのステップの直前に解決して `options.spec` へ渡す
- `SUMMARY`: ステップの 1 行の説明
- `run(root, write, options)`: （ステップの結果, 明細）を返す。`write` が偽なら何も書かない

並びと一覧は `registry.py` が持つ。保存の配置や書式を変える版を出すときは、同じ変更の中でステップを足す。
"""

from dataclasses import dataclass

from target_spec import TargetSpec


@dataclass(frozen=True)
class Options:
    """入口が、ステップへ渡す入力。ステップは、自分が使うものだけを読む。"""

    spec: TargetSpec | None = None
    token: str | None = None
