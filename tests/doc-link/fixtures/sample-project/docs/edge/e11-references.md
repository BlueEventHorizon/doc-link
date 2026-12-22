---
doc_link_id: dl-d00016
---

# 参照の種類<!-- dl-s00070 -->

## リファレンスリンク<!-- dl-s00071 -->

title に識別子がある: [コア要件][req]。title の無い: [設計][des-plain]。

## 壊れた参照<!-- dl-s00072 -->

存在しない文書: [消えた][gone]。存在しない節: [節][nosection]。パスが違う: [要件][moved]。

## インラインリンク<!-- dl-s00073 -->

インライン: [コア要件](../specs/requirement/req-core.md "dl-d00003")。外部: [例](https://example.com)。

## 同じ文書の中<!-- dl-s00074 -->

[参照リンクの節](#参照の種類)。[存在しない見出し](#存在しない)。

## コードの中<!-- dl-s00075 -->

`[コードの中][req]` は参照ではない。

```markdown
[フェンスの中][req]

[req]: ../specs/requirement/req-core.md "dl-d00003"
```

[req]: ../specs/requirement/req-core.md "dl-d00003"
[des-plain]: ../specs/design/des-core.md
[gone]: ../specs/requirement/gone.md "dl-d99999"
[nosection]: ../specs/requirement/req-core.md "dl-s99999"
[moved]: ../old/req-core.md "dl-d00003"
