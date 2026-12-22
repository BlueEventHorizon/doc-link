"""script の引数解析の共通部品。

全 script は `argparse.ArgumentParser` を直接使わず、この `ArgumentParser` を使う（使い忘れは試験が検出する）。

`argparse` は、`--key specs` のようにオプション名と値が空白でつながった 1 つの引数を、位置引数として扱い、
「unrecognized arguments」としか言わない。原因（引数の区切り）が読み取れないので、この形を、原因と直し方を
示して拒否する。終了コード `2`・標準出力が空であることは、`argparse` 自身の `error` で終えるので変わらない。
"""

import argparse

JOINED_OPTION_MESSAGE = (
    "引数 {item!r} は 1 つの値として渡されている。オプション名と値は、空白でつなげず、"
    "別々の引数として渡す（例: `--key specs` は `--key` と `specs` の 2 つの引数）"
)


def is_joined_option(item: str) -> bool:
    """`--key specs` のように、オプション名と値が空白でつながった 1 つの引数か。長いオプション名は空白を含まない。"""
    return item.startswith("--") and any(char.isspace() for char in item)


def joined_option_message(item: str) -> str:
    return JOINED_OPTION_MESSAGE.format(item=item)


class ArgumentParser(argparse.ArgumentParser):
    """オプション名と値が空白でつながった引数を、原因を示して拒否する `argparse.ArgumentParser`。

    サブコマンドのパーサは、親と同じクラスで作られる（`add_subparsers` の既定）ので、同じ拒否が効く。
    """

    def parse_known_args(self, args=None, namespace=None):
        known, extras = super().parse_known_args(args, namespace)
        for item in extras:
            if is_joined_option(item):
                self.error(joined_option_message(item))
        return known, extras
