"""Common controls for desktop input forms."""

from math import isfinite

from PySide6.QtWidgets import QDialogButtonBox, QHBoxLayout, QLineEdit


def _buttons(dialog, layout):
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)


def _number(field):
    try:
        value = float(field.text())
        if isfinite(value):
            return value
    except ValueError:
        pass
    field.setFocus()
    raise ValueError("선택한 칸에 유효한 숫자를 입력하세요.")


def _fields(form, label, values):
    row = QHBoxLayout()
    fields = [QLineEdit(str(value)) for value in values]
    for field in fields:
        row.addWidget(field)
    form.addRow(label, row)
    return fields
