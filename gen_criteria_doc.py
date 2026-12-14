#!/usr/bin/env python3
"""
Справочник критериев из реестра `pipeline/checklist.py`.

Генерируется кодом, а не пишется руками: справочник, набранный отдельно,
разойдётся с реестром при первой же правке, и расхождение заметят не сразу.
Источник истины один — реестр.

    .venv/bin/python gen_criteria_doc.py > КРИТЕРИИ.md
"""
from __future__ import annotations

from datetime import date

from pipeline.checklist import (BLOCKS, CRITERIA, SOURCE_NAMES, of_block,
                                blocks_present, CHECKLIST_VERSION)
from pipeline.score import SIGNAL_CRITERIA

STATE_RU = {"implemented": "реализован", "validated": "проверен",
            "not_implemented": "не реализован", "unknown": "неизвестно"}

CASE_BASED = {"6.2", "6.3", "6.4"}


def main() -> None:
    L = [f"# Критерии аудита Instagram",
         "",
         f"Сгенерирован из `pipeline/checklist.py` {date.today():%d.%m.%Y}. "
         f"Руками не править — правка уйдёт при следующей генерации.",
         "",
         f"ТЗ версии {CHECKLIST_VERSION}: {len(CRITERIA)} критериев "
         f"в {len(blocks_present())} блоках, каждый 0, 1 или 2 балла. "
         f"Максимум при полной применимости — {2 * len(CRITERIA)}.",
         "",
         "**Статусы оценки.** `выполнено` — 2, `частично` — 1, "
         "`не выполнено` — 0, `недостаточно данных` и `неприменимо` — без "
         "балла. Ноль означает «проверили, не выполнено», и только это.",
         "",
         "**Три показателя считаются вместе и показываются рядом:** "
         "итоговый балл, доля полного выполнения, покрытие проверки. "
         "Один вместо трёх создаёт ложную картину.",
         "",
         "**Источники.** " + "; ".join(f"`{k}` — {v}"
                                       for k, v in SOURCE_NAMES.items()) + ".",
         ""]

    no_partial = [c.id for c in CRITERIA if not c.partial_allowed]
    L += [f"**Без промежуточного балла** (только 0 или 2): "
          f"{', '.join(no_partial)}.", ""]

    deps = [(c.id, c.depends_on) for c in CRITERIA if c.depends_on]
    L += ["**Зависимые проверки.** Если ведущий критерий не выполнен, "
          "зависимый становится неприменим, и первичный пробел не штрафуется "
          "дважды: " + "; ".join(f"{a} ← {b}" for a, b in deps) + ".", "",
          "---", ""]

    for b in blocks_present():
        cs = of_block(b)
        L += [f"## Блок {b}. {BLOCKS[b]}", ""]
        for c in cs:
            how = ("доля кейсов с признаком" if c.id in CASE_BASED
                   else "признаки из `signals.py`" if c.id in SIGNAL_CRITERIA
                   else "—")
            L += [f"### {c.id} {c.title}", "",
                  f"- **Источники:** {', '.join(c.required_sources)}",
                  f"- **Извлекается:** {', '.join(c.extraction_fields)}",
                  f"- **Как проверяется:** {c.evaluation_method}",
                  f"- **Откуда признаки:** {how}",
                  f"- **Промежуточный балл:** "
                  f"{'да' if c.partial_allowed else 'нет, только 0 или 2'}",
                  f"- **Состояние:** {STATE_RU[c.implementation_status]}, "
                  f"правило версии {c.rule_version}"]
            if c.depends_on:
                L.append(f"- **Зависит от:** {c.depends_on}")
            if c.ideal:
                L += ["", f"**Эталон.** {c.ideal}"]
            if c.value:
                L += ["", f"**За что отвечает.** {c.value}"]
            if c.notes:
                L += ["", f"{c.notes}"]
            L.append("")
    print("\n".join(L))


if __name__ == "__main__":
    main()
