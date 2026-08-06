"""Focused Batch Rules control surface.

The Batch dialog owns queueing and execution.  This widget owns just the
single edit-source choice, its optional preset, and the independent
background override so those rules cannot drift apart.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QComboBox, QFormLayout, QGroupBox, QLabel, QWidget

from image_engine_app.engine.models import BackgroundRemovalMode, BatchEditSource
from image_engine_app.ui.common.shell_tokens import SHELL_GEOMETRY


@dataclass(frozen=True)
class BatchRuleSelection:
    """The three independent batch preparation choices owned by this panel."""

    edit_source: BatchEditSource
    selected_preset_name: str | None
    background_removal_override: str | None


class BatchRulesPanel(QGroupBox):
    """Present one explicit source of edits and an optional background override."""

    changed = Signal()

    _SOURCE_HINTS = {
        BatchEditSource.KEEP_EACH: "Each selected asset keeps the controls already saved on it.",
        BatchEditSource.CHOSEN_PRESET: "Choose one preset below. Batch applies it only to compatible assets.",
        BatchEditSource.COPY_ACTIVE: "Copies the active workspace asset's controls to every selected item.",
        BatchEditSource.SMART_MATCH: "Chooses a safe compatible preset for each selected item.",
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Batch Rules", parent)
        self._controls_enabled = False
        self._edit_source_combo = QComboBox(self)
        self._preset_combo = QComboBox(self)
        self._background_combo = QComboBox(self)
        self._source_hint = QLabel(self)
        self._preset_row_label = QLabel("Preset:", self)

        self._build_ui()
        self._wire()
        self._refresh_presentation()

    @property
    def edit_source_combo(self) -> QComboBox:
        """Expose the source combo for focused dialog integration and tests."""

        return self._edit_source_combo

    @property
    def preset_combo(self) -> QComboBox:
        """Expose the optional preset combo for focused dialog integration and tests."""

        return self._preset_combo

    @property
    def background_combo(self) -> QComboBox:
        """Expose the background override combo for focused dialog integration and tests."""

        return self._background_combo

    def selection(self) -> BatchRuleSelection:
        """Return the rule selection, omitting a preset unless that source is active."""

        edit_source = BatchEditSource(str(self._edit_source_combo.currentData()))
        preset_name = None
        if edit_source is BatchEditSource.CHOSEN_PRESET and self._preset_combo.currentData():
            preset_name = str(self._preset_combo.currentData()).strip() or None
        background_override = (
            str(self._background_combo.currentData()).strip()
            if self._background_combo.currentData()
            else None
        )
        return BatchRuleSelection(
            edit_source=edit_source,
            selected_preset_name=preset_name,
            background_removal_override=background_override,
        )

    def has_valid_selection(self) -> bool:
        """Return whether the active edit source has all required choices."""

        selection = self.selection()
        return selection.edit_source is not BatchEditSource.CHOSEN_PRESET or bool(selection.selected_preset_name)

    def set_available_presets(self, preset_entries: list[object]) -> None:
        """Refresh the shared preset catalog while preserving a valid selection."""

        current = self._preset_combo.currentData()
        entries: list[tuple[str, str, str]] = []
        seen: set[str] = set()
        for raw in preset_entries:
            name = str(getattr(raw, "name", raw) or "").strip()
            if not name or name in seen:
                continue
            seen.add(name)
            label = str(getattr(raw, "label", name) or name).strip() or name
            tooltip = str(getattr(raw, "scope_text", "") or "").strip()
            entries.append((name, label, tooltip))

        self._preset_combo.blockSignals(True)
        self._preset_combo.clear()
        self._preset_combo.addItem("Choose preset...", None)
        for name, label, tooltip in entries:
            self._preset_combo.addItem(label, name)
            if tooltip:
                self._preset_combo.setItemData(
                    self._preset_combo.count() - 1,
                    tooltip,
                    Qt.ItemDataRole.ToolTipRole,
                )

        names = [name for name, _label, _tooltip in entries]
        self._preset_combo.setCurrentIndex(names.index(current) + 1 if current in names else 0)
        self._preset_combo.blockSignals(False)
        self._refresh_presentation()

    def set_controls_enabled(self, enabled: bool) -> None:
        """Enable or lock the rule controls as the Batch dialog enters a run."""

        self._controls_enabled = bool(enabled)
        self._refresh_presentation()

    def _build_ui(self) -> None:
        layout = QFormLayout(self)
        layout.setContentsMargins(
            SHELL_GEOMETRY.card_margin,
            12,
            SHELL_GEOMETRY.card_margin,
            SHELL_GEOMETRY.card_margin,
        )
        layout.setHorizontalSpacing(SHELL_GEOMETRY.gap)
        layout.setVerticalSpacing(SHELL_GEOMETRY.gap)
        layout.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)

        self._edit_source_combo.addItem("Keep each asset's controls", BatchEditSource.KEEP_EACH.value)
        self._edit_source_combo.addItem("Apply one preset", BatchEditSource.CHOSEN_PRESET.value)
        self._edit_source_combo.addItem("Copy active asset controls", BatchEditSource.COPY_ACTIVE.value)
        self._edit_source_combo.addItem("Smart match each asset", BatchEditSource.SMART_MATCH.value)
        self._edit_source_combo.setToolTip("Choose exactly one source of control settings for this run.")
        layout.addRow("Edit source:", self._edit_source_combo)

        self._source_hint.setObjectName("shellHint")
        self._source_hint.setWordWrap(True)
        self._source_hint.setProperty("fullWidthInfo", True)
        layout.addRow(self._source_hint)

        self._preset_combo.addItem("Choose preset...", None)
        self._preset_combo.setMinimumWidth(220)
        self._preset_combo.setToolTip("The selected preset is applied to each compatible batch item.")
        layout.addRow(self._preset_row_label, self._preset_combo)

        self._background_combo.addItem("Keep each asset setting", None)
        self._background_combo.addItem("Force white cutout", BackgroundRemovalMode.WHITE.value)
        self._background_combo.addItem("Force black cutout", BackgroundRemovalMode.BLACK.value)
        self._background_combo.addItem("Force cutout off", BackgroundRemovalMode.OFF.value)
        self._background_combo.setToolTip(
            "Optional batch-wide override for edge-connected white or black background removal."
        )
        layout.addRow("Background override:", self._background_combo)

    def _wire(self) -> None:
        self._edit_source_combo.currentIndexChanged.connect(self._on_selection_changed)
        self._preset_combo.currentIndexChanged.connect(self._on_selection_changed)
        self._background_combo.currentIndexChanged.connect(self.changed)

    def _on_selection_changed(self, _index: int) -> None:
        self._refresh_presentation()
        self.changed.emit()

    def _refresh_presentation(self) -> None:
        edit_source = BatchEditSource(str(self._edit_source_combo.currentData()))
        use_preset = edit_source is BatchEditSource.CHOSEN_PRESET
        has_presets = self._preset_combo.count() > 1

        self._source_hint.setText(self._SOURCE_HINTS[edit_source])
        if use_preset and not has_presets:
            self._source_hint.setText("No presets are available yet. Create one in Preset Manager, then return here.")

        self._preset_row_label.setVisible(use_preset)
        self._preset_combo.setVisible(use_preset)
        self._edit_source_combo.setEnabled(self._controls_enabled)
        self._preset_combo.setEnabled(self._controls_enabled and use_preset and has_presets)
        self._background_combo.setEnabled(self._controls_enabled)
