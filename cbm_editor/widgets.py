from .foundation import *
from . import foundation as foundation_module
import weakref
from PyQt6.QtCore import QAbstractAnimation, QRegularExpression, QEasingCurve, QModelIndex, QParallelAnimationGroup, QPropertyAnimation, QRect, QSignalBlocker, QVariantAnimation
from PyQt6.QtGui import QFontInfo, QPalette, QRegularExpressionValidator, QTransform
from PyQt6.QtWidgets import QFrame, QGraphicsEffect, QGraphicsOpacityEffect, QStyleFactory, QStyleOptionViewItem, QTreeView

register_shared_globals(globals())

def paint_gl_frame(widget, draw, *args):
    if getattr(widget, '_drawing_gl_frame', False) or widget.window().isMinimized() or not widget.isValid():
        return False
    widget._drawing_gl_frame = True
    painter = QPainter()
    try:
        if not painter.begin(widget):
            return False
        draw(painter, *args)
        return True
    finally:
        if painter.isActive():
            painter.end()
        widget._drawing_gl_frame = False

class OutputSuppressor:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

ACTIVE_UI_ANIMATIONS = weakref.WeakSet()

def widget_ui_brightness(widget):
    current = widget
    while current is not None:
        if hasattr(current, "ui_brightness"):
            return max(0, min(255, int(current.ui_brightness)))
        current = current.parentWidget()
    return 60

def widget_ui_scale(widget):
    return widget_global_scale(widget)

class MillisecondEdit(QLineEdit):
    def __init__(self, parent):
        super().__init__(parent)
        self.setValidator(QRegularExpressionValidator(QRegularExpression("[0-9]{0,9}"), self))
        self.setFrame(False)
        self.setStyleSheet(f"""
            QLineEdit {{
                padding: 0;
                margin: 0;
                background: transparent;
                border: none;
                border-radius: 0;
                border-bottom: 1px solid {UI_THEME['accent']};
            }}
        """)

class TimingReadout(QWidget):
    seekRequested = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._timestamp = '00:00:000'
        self._milliseconds = '0 ms'
        self._editor = None
        self.setMouseTracking(True)
        self._scale = 1.0
        self._background_cache = None
        self._background_cache_signature = None
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def invalidate_background_cache(self):
        self._background_cache = None
        self._background_cache_signature = None
        self.update()

    def _sync_background_opacity(self):
        self.setAttribute(
            Qt.WidgetAttribute.WA_OpaquePaintEvent,
            isinstance(self.parentWidget(), SidebarGroupBox)
            and callable(getattr(self.window(), 'ensure_ui_background_surface', None))
            and self.graphicsEffect() is None,
        )

    def event(self, event):
        result = super().event(event)
        if event.type() in (QEvent.Type.ParentChange, QEvent.Type.Show):
            self._sync_background_opacity()
        return result

    def setGraphicsEffect(self, effect):
        super().setGraphicsEffect(effect)
        self._sync_background_opacity()

    def _paint_background(self, painter):
        window = self.window()
        group = self.parentWidget()
        surface = window.ensure_ui_background_surface()
        dpr = max(1.0, float(self.devicePixelRatioF()))
        value = get_ui_background_brightness(getattr(window, 'ui_brightness', 60))
        origin = self.mapTo(window, QPoint())
        group_origin = QPoint(-self.x(), -self.y())
        signature = (
            self.width(), self.height(), dpr,
            origin.x(), origin.y(), surface.cacheKey() if surface is not None else value,
            group_origin.x(), group_origin.y(),
            group.width(), group.height(), widget_ui_scale(group),
        )
        if self._background_cache_signature != signature:
            background = QPixmap(
                max(1, int(math.ceil(self.width() * dpr))),
                max(1, int(math.ceil(self.height() * dpr))),
            )
            background.setDevicePixelRatio(dpr)
            background.fill(QColor(value, value, value))
            background_painter = QPainter(background)
            if surface is not None:
                background_painter.drawPixmap(QPointF(-origin.x(), -origin.y()), surface)
            background_painter.translate(group_origin)
            group.paint_background(background_painter)
            background_painter.end()
            self._background_cache = background
            self._background_cache_signature = signature
        painter.drawPixmap(QPointF(), self._background_cache)

    def milliseconds_rect(self):
        timestamp_font, font = self.text_fonts()
        metrics = QFontMetrics(font)
        width = min(self.width(), metrics.horizontalAdvance(self._milliseconds) + 10)
        return QRect((self.width() - width) // 2, QFontMetrics(timestamp_font).height(), width, metrics.height())

    def mouseMoveEvent(self, event):
        over_ms = self.milliseconds_rect().contains(event.pos())
        self.setCursor(Qt.CursorShape.IBeamCursor if over_ms else Qt.CursorShape.ArrowCursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        rect = self.milliseconds_rect()
        if event.button() != Qt.MouseButton.LeftButton or not rect.contains(event.pos()) or self._editor:
            return super().mousePressEvent(event)
        editor = self._editor = MillisecondEdit(self)
        editor.setAlignment(Qt.AlignmentFlag.AlignCenter)
        editor.setFont(self.text_fonts()[1])
        width = min(self.width(), editor.fontMetrics().horizontalAdvance("000000000") + 10)
        editor.setGeometry((self.width() - width) // 2, rect.top() - 2, width, rect.height() + 5)
        editor.setText(self._milliseconds.removesuffix(" ms"))
        editor.installEventFilter(self)
        editor.show()
        editor.setFocus()
        editor.selectAll()
        self.update()

    def eventFilter(self, obj, event):
        if obj is self._editor:
            if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if event.key() == Qt.Key.Key_Escape:
                    obj.clear()
                else:
                    obj.setModified(True)
                obj.clearFocus()
                return True
            if event.type() == QEvent.Type.FocusOut:
                self._editor = None
                obj.deleteLater()
                self.update()
                if obj.isModified() and obj.text() and obj.hasAcceptableInput():
                    self.seekRequested.emit(int(obj.text()))
        return super().eventFilter(obj, event)

    def set_values(self, timestamp, milliseconds):
        if timestamp != self._timestamp or milliseconds != self._milliseconds:
            self._timestamp = timestamp
            self._milliseconds = milliseconds
            self.update()

    def set_scale(self, scale):
        if self._scale != scale:
            self._scale = scale
            self.updateGeometry()
            self.update()

    def text_fonts(self):
        timestamp_font = QFont(self.font())
        timestamp_font.setPixelSize(max(8, int(round(18 * self._scale))))
        timestamp_font.setBold(True)
        milliseconds_font = QFont(self.font())
        milliseconds_font.setPixelSize(max(7, int(round(13 * self._scale))))
        milliseconds_font.setBold(False)
        return timestamp_font, milliseconds_font

    def sizeHint(self):
        timestamp_font, milliseconds_font = self.text_fonts()
        timestamp_metrics = QFontMetrics(timestamp_font)
        milliseconds_metrics = QFontMetrics(milliseconds_font)
        width = max(timestamp_metrics.horizontalAdvance('000000:00:000'), milliseconds_metrics.horizontalAdvance('000000000 ms')) + 8
        height = timestamp_metrics.height() + milliseconds_metrics.height() + max(4, int(round(10 * self._scale)))
        return QSize(width, height)

    def paintEvent(self, event):
        painter = QPainter(self)
        if self.testAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent):
            self._paint_background(painter)
        timestamp_font, milliseconds_font = self.text_fonts()
        timestamp_height = QFontMetrics(timestamp_font).height()
        milliseconds_height = QFontMetrics(milliseconds_font).height()
        painter.setFont(timestamp_font)
        painter.setPen(QColor(UI_THEME['accent']))
        painter.drawText(QRect(0, 0, self.width(), timestamp_height), Qt.AlignmentFlag.AlignCenter, self._timestamp)
        painter.setFont(milliseconds_font)
        painter.setPen(QColor('#333333' if widget_ui_brightness(self) > 180 else UI_THEME['text_secondary']))
        if self._editor is None:
            painter.drawText(QRect(0, timestamp_height, self.width(), milliseconds_height), Qt.AlignmentFlag.AlignCenter, self._milliseconds)

class RoundedScrollBar(QScrollBar):
    def __init__(self, orientation, parent=None):
        super().__init__(orientation, parent)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setAutoFillBackground(False)

    def sync_container_background(self):
        container = self.parentWidget()
        if container is None or container.objectName() not in ("qt_scrollarea_vcontainer", "qt_scrollarea_hcontainer"):
            return
        if not container.property("roundedScrollContainer"):
            container.setProperty("roundedScrollContainer", True)
            container.setStyleSheet("background: transparent; border: none;")
            container.setAutoFillBackground(False)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        brightness = widget_ui_brightness(self)
        if self.property("dropdownScrollBar"):
            top = 6.0
            bottom = 6.0
            center_x = self.width() * 0.5
            available = max(1.0, self.height() - top - bottom)
            bar_width = 8.0
            track = QRectF(center_x - bar_width * 0.5, top, bar_width, available)
            track_value = max(0, brightness - 20)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(track_value, track_value, track_value))
            painter.drawRoundedRect(track, bar_width * 0.5, bar_width * 0.5)
            total = max(1, self.maximum() - self.minimum() + self.pageStep())
            handle_height = min(available, max(24.0, available * self.pageStep() / total))
            travel = max(0.0, available - handle_height)
            value_range = max(1, self.maximum() - self.minimum())
            handle_y = top + travel * (self.value() - self.minimum()) / value_range
            handle = QRectF(track.left(), handle_y, track.width(), handle_height)
            hovered = handle.contains(QPointF(self.mapFromGlobal(QCursor.pos())))
            color = QColor(UI_THEME["accent_hover"] if hovered else UI_THEME["accent"])
            if not self.isEnabled():
                color.setAlpha(100)
            painter.setBrush(color)
            painter.drawRoundedRect(handle, bar_width * 0.5, bar_width * 0.5)
            painter.end()
            return
        transparent_track = bool(self.property("transparentTrack"))
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if not transparent_track:
            track_value = max(0, brightness - 20)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(track_value, track_value, track_value))
            radius = min(rect.width(), rect.height()) * 0.5
            painter.drawRoundedRect(rect, radius, radius)

        option = QStyleOptionSlider()
        self.initStyleOption(option)
        handle = QRectF(self.style().subControlRect(
            QStyle.ComplexControl.CC_ScrollBar,
            option,
            QStyle.SubControl.SC_ScrollBarSlider,
            self,
        ))
        if handle.width() > 0 and handle.height() > 0:
            pointer = self.mapFromGlobal(QCursor.pos())
            hovered = handle.contains(QPointF(pointer))
            color = QColor(UI_THEME["accent_hover"] if hovered else UI_THEME["accent"])
            if not self.isEnabled():
                color.setAlpha(100)
            inset = 0.5 if min(handle.width(), handle.height()) <= 10 else 2.0
            handle.adjust(inset, inset, -inset, -inset)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
            radius = min(handle.width(), handle.height()) * 0.5
            painter.drawRoundedRect(handle, radius, radius)
        painter.end()

    def event(self, event):
        result = super().event(event)
        if event.type() in (QEvent.Type.ParentChange, QEvent.Type.Show, QEvent.Type.StyleChange, QEvent.Type.Polish, QEvent.Type.PolishRequest):
            self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
            self.setAutoFillBackground(False)
            self.sync_container_background()
        return result

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event):
        self.update()
        super().mouseMoveEvent(event)

def activate_ui_animation(target):
    ACTIVE_UI_ANIMATIONS.add(target)

def update_ui_animations():
    if not ACTIVE_UI_ANIMATIONS:
        return
    now = time.perf_counter()
    for target in tuple(ACTIVE_UI_ANIMATIONS):
        try:
            if not target.advance_ui_animation(now):
                ACTIVE_UI_ANIMATIONS.discard(target)
        except RuntimeError:
            ACTIVE_UI_ANIMATIONS.discard(target)

_QtPushButton = QPushButton
_QtCheckBox = QCheckBox
_QtSlider = QSlider
_QtComboBox = QComboBox

def _button_surface_rect(button, option):
    contents = button.style().subElementRect(
        QStyle.SubElement.SE_PushButtonContents,
        option,
        button,
    )
    bounds = option.rect
    left_gap = max(0, contents.x() - bounds.x())
    right_gap = max(
        0,
        bounds.x() + bounds.width() - contents.x() - contents.width(),
    )
    top_gap = max(0, contents.y() - bounds.y())
    bottom_gap = max(
        0,
        bounds.y() + bounds.height() - contents.y() - contents.height(),
    )

    return QRectF(bounds).adjusted(
        max(0, left_gap - right_gap),
        max(0, top_gap - bottom_gap),
        -max(0, right_gap - left_gap),
        -max(0, bottom_gap - top_gap),
    )

def _combo_surface_rect(combo, option):
    frame = QRectF(combo.style().subControlRect(
        QStyle.ComplexControl.CC_ComboBox,
        option,
        QStyle.SubControl.SC_ComboBoxFrame,
        combo,
    ))
    arrow = combo.style().subControlRect(
        QStyle.ComplexControl.CC_ComboBox,
        option,
        QStyle.SubControl.SC_ComboBoxArrow,
        combo,
    )
    if arrow.height() > 0:
        arrow_bottom = arrow.y() + arrow.height()
        frame_bottom = frame.y() + frame.height()
        frame.setBottom(min(frame_bottom, arrow_bottom))
    return frame

def _control_overlay_radius(control, surface):
    current = control
    scale = 1.0
    while current is not None:
        if hasattr(current, "global_scale"):
            scale = max(0.1, float(current.global_scale))
            break
        current = current.parentWidget()
    return min(5.0 * scale, surface.width() * 0.5, surface.height() * 0.5)

class AnimatedPushButton(_QtPushButton):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._action_last_frame = time.perf_counter()
        self._action_pulse = 0.0
        self._hover_progress = 0.0
        self._hover_target = 0.0
        self._switch_reveal_started = 0.0
        self._switch_reveal_active = False
        self.clicked.connect(self.trigger_action_pulse)

    def trigger_switch_reveal(self, delay=0.0):
        self._switch_reveal_started = time.perf_counter() + delay
        self._switch_reveal_active = True
        activate_ui_animation(self)

    def trigger_action_pulse(self):
        self._action_pulse = 1.0
        self._action_last_frame = time.perf_counter()
        activate_ui_animation(self)

    def advance_ui_animation(self, now):
        dt = min(0.05, max(0.0, now - self._action_last_frame))
        self._action_last_frame = now
        self._action_pulse = max(0.0, self._action_pulse - dt / 0.16)
        hover_step = dt / 0.12
        if self._hover_progress < self._hover_target:
            self._hover_progress = min(self._hover_target, self._hover_progress + hover_step)
        elif self._hover_progress > self._hover_target:
            self._hover_progress = max(self._hover_target, self._hover_progress - hover_step)
        if self._switch_reveal_active and now - self._switch_reveal_started >= 0.19:
            self._switch_reveal_active = False
        self.update()
        return self._action_pulse > 0.001 or abs(self._hover_progress - self._hover_target) > 0.001 or self._switch_reveal_active

    def enterEvent(self, event):
        if self.isEnabled():
            self._hover_target = 1.0
            self._action_last_frame = time.perf_counter()
            activate_ui_animation(self)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover_target = 0.0
        self._action_last_frame = time.perf_counter()
        activate_ui_animation(self)
        super().leaveEvent(event)

    def paintEvent(self, event):
        stable_pressed_label = bool(self.property("stable_pressed_label"))
        button_option = QStyleOptionButton()
        self.initStyleOption(button_option)
        button_option.state &= ~QStyle.StateFlag.State_MouseOver
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self._switch_reveal_active:
            reveal = max(0.0, min(1.0, (time.perf_counter() - self._switch_reveal_started) / 0.19))
            eased = 1.0 - (1.0 - reveal) ** 3
            painter.setOpacity(eased)
            painter.translate(0.0, 5.0 * (1.0 - eased))
        depth_preview = bool(self.property("depth_preview"))
        if depth_preview:
            lift = 2.0 * self._hover_progress if not self.isDown() else 0.0
            shadow = QColor(0, 0, 0, int(56 + 45 * self._hover_progress))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(shadow)
            painter.drawRoundedRect(self.rect().adjusted(3, 6, -3, -1), 6, 6)
            painter.translate(0.0, -lift)
        self.style().drawControl(QStyle.ControlElement.CE_PushButtonBevel, button_option, painter, self)
        overlay_strength = (
            min(1.0, self._hover_progress * 0.16 + self._action_pulse * 0.62)
            if self.isEnabled()
            else 0.0
        )
        if overlay_strength > 0.001:
            overlay = QColor(255, 255, 255)
            overlay.setAlpha(int(round(255 * overlay_strength)))
            surface_option = QStyleOptionButton(button_option)
            surface_option.state &= ~QStyle.StateFlag.State_Sunken
            surface_option.state |= QStyle.StateFlag.State_Raised
            surface = _button_surface_rect(self, surface_option)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(overlay)
            radius = _control_overlay_radius(self, surface)
            painter.drawRoundedRect(surface, radius, radius)
        if depth_preview and self._hover_progress > 0.001:
            edge = QColor(UI_THEME["accent"])
            edge.setAlpha(int(105 * self._hover_progress))
            painter.setPen(QPen(edge, 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(self.rect().adjusted(1, 1, -2, -4), 6, 6)
        label_option = QStyleOptionButton(button_option)
        if stable_pressed_label:
            label_option.state &= ~QStyle.StateFlag.State_Sunken
            label_option.state |= QStyle.StateFlag.State_Raised
        label_offset_x = int(self.property("stable_label_offset_x") or 0)
        if label_offset_x:
            label_option.rect.translate(label_offset_x, 0)
        if not self.isDown():
            label_option.rect.translate(0, -1)
        self.style().drawControl(QStyle.ControlElement.CE_PushButtonLabel, label_option, painter, self)
        painter.end()

class ToolRowExitOverlay(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet("background: transparent; border: none;")
        self._pixmap = None
        self._started = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(lambda: self.advance_ui_animation(time.perf_counter()))
        self.hide()

    def start(self, pixmap):
        self._pixmap = pixmap
        self._started = time.perf_counter()
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self._timer.start()

    def advance_ui_animation(self, now):
        if now - self._started >= 0.14:
            self._pixmap = None
            self._timer.stop()
            self.hide()
            return False
        self.update()
        return True

    def paintEvent(self, event):
        if self._pixmap is None:
            return
        progress = max(0.0, min(1.0, (time.perf_counter() - self._started) / 0.14))
        painter = QPainter(self)
        painter.setOpacity((1.0 - progress) ** 2)
        painter.drawPixmap(QPointF(0.0, -6.0 * progress), self._pixmap)
        painter.end()

class ViewTransitionCurtain(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet("background: transparent; border: none;")
        self.progress = 0.0
        self.hide()

    def set_progress(self, progress):
        progress = max(0.0, min(1.0, progress))
        if abs(progress - self.progress) > 0.001:
            self.progress = progress
            self.update()

    def paintEvent(self, event):
        if self.progress <= 0.0:
            return
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(20, 20, 24, int(255 * self.progress)))
        painter.end()

foundation_module.ANIMATED_PUSH_BUTTON_CLASS = AnimatedPushButton

_FoundationColorPickerButton = ColorPickerButton

class ColorPickerButton(_FoundationColorPickerButton, AnimatedPushButton):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setProperty("stable_pressed_label", True)
        self.setProperty("stable_label_offset_x", max(6, int(round(12 * widget_ui_scale(self)))))
        self.apply_ui_scale()

QPushButton = AnimatedPushButton
QCheckBox = _QtCheckBox
QSlider = _QtSlider

class CleanSpinBox(QSpinBox):
    def wheelEvent(self, e: QWheelEvent):
        super().wheelEvent(e)
        self.lineEdit().deselect()
    def contextMenuEvent(self, e):
        pass

class HoverListWidget(QListWidget):
    itemHovered = pyqtSignal(QListWidgetItem)
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
    def mouseMoveEvent(self, e: QMouseEvent):
        item = self.itemAt(e.pos())
        if item:
            self.itemHovered.emit(item)
        super().mouseMoveEvent(e)

class HoverButton(QPushButton):
    def __init__(self, text, hover_cb=None, parent=None):
        super().__init__(text, parent)
        self.hover_cb = hover_cb
        self.setMouseTracking(True)
    def enterEvent(self, e):
        if self.hover_cb: self.hover_cb()
        super().enterEvent(e)

class EmbeddedActionMenu(QWidget):
    closed = pyqtSignal()

    def __init__(self, anchor, parent):
        super().__init__(parent)
        self.anchor = anchor
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.content_layout = QVBoxLayout(self)
        self._opacity_effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._opacity_effect)
        self._opacity_effect.setEnabled(False)
        self._animation = QParallelAnimationGroup(self)
        self._move_animation = QPropertyAnimation(self, b'pos', self._animation)
        self._fade_animation = QPropertyAnimation(self._opacity_effect, b'opacity', self._animation)
        self._animation.addAnimation(self._move_animation)
        self._animation.addAnimation(self._fade_animation)
        self._animation.finished.connect(self._finish_animation)
        self._rest_position = QPoint()
        self._closing = False
        self._on_closed = None
        self._filter_installed = False
        self._open_timer = QTimer(self)
        self._open_timer.setInterval(16)
        self._open_timer.timeout.connect(self._advance_open_animation)
        self._open_progress = 0.0
        self.hide()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        brightness = widget_ui_brightness(self)
        surface = max(0, brightness - 26)
        depth = max(0, brightness - int(20 + brightness / 255.0 * 30))
        painter.setBrush(QColor(surface, surface, surface))
        painter.setPen(QPen(QColor(depth, depth, depth), max(1.0, widget_ui_scale(self))))
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = max(8.0, 12.0 * widget_ui_scale(self))
        painter.drawRoundedRect(rect, radius, radius)

    def anchor_position(self):
        parent = self.parentWidget()
        scale = widget_ui_scale(self)
        gap = max(2, int(round(4 * scale)))
        margin = max(4, int(round(8 * scale)))
        point = parent.mapFromGlobal(self.anchor.mapToGlobal(QPoint(0, self.anchor.height() + gap)))
        centered_x = point.x() + (self.anchor.width() - self.width()) // 2
        x = min(max(margin, centered_x), max(margin, parent.width() - self.width() - margin))
        y = point.y()
        if y + self.height() + margin > parent.height():
            y = parent.mapFromGlobal(self.anchor.mapToGlobal(QPoint(0, -self.height() - gap))).y()
        y = min(max(margin, y), max(margin, parent.height() - self.height() - margin))
        return QPoint(x, y)

    def open_animated(self):
        self.ensurePolished()
        self.content_layout.activate()
        self.adjustSize()
        self._rest_position = self.anchor_position()
        offset = max(6, int(round(10 * widget_ui_scale(self))))
        start = self._rest_position + QPoint(0, -offset)
        self._closing = False
        self._opacity_effect.setEnabled(True)
        self._opacity_effect.setOpacity(0.0)
        self.move(start)
        self.show()
        self.raise_()
        self.setFocus()
        app = QApplication.instance()
        if app is not None and not self._filter_installed:
            app.installEventFilter(self)
            self._filter_installed = True
        self.repaint()
        QTimer.singleShot(16, self._begin_open_animation)

    def _begin_open_animation(self):
        if self.isVisible() and not self._closing:
            self._open_start_position = self.pos()
            self._open_start_opacity = self._opacity_effect.opacity()
            self._open_progress = 0.0
            self._open_last_tick = time.perf_counter()
            self._open_timer.start()

    def _advance_open_animation(self):
        now = time.perf_counter()
        elapsed = min(0.035, max(0.016, now - self._open_last_tick))
        self._open_last_tick = now
        self._open_progress = min(1.0, self._open_progress + elapsed / 0.15)
        eased = 1.0 - (1.0 - self._open_progress) ** 3
        start = self._open_start_position
        end = self._rest_position
        self.move(QPoint(round(start.x() + (end.x() - start.x()) * eased), round(start.y() + (end.y() - start.y()) * eased)))
        self._opacity_effect.setOpacity(self._open_start_opacity + (1.0 - self._open_start_opacity) * eased)
        if self._open_progress >= 1.0:
            self._open_timer.stop()
            self._opacity_effect.setEnabled(False)

    def reopen_animated(self):
        if not self._closing or self._on_closed is not None:
            return
        self._animation.stop()
        self._closing = False
        self._opacity_effect.setEnabled(True)
        self._begin_open_animation()

    def dismiss(self, on_closed=None):
        if self._closing:
            return
        self._closing = True
        self._on_closed = on_closed
        self._open_timer.stop()
        self._animation.stop()
        self._opacity_effect.setEnabled(True)
        offset = max(6, int(round(8 * widget_ui_scale(self))))
        self._start_animation(self.pos(), self._rest_position + QPoint(0, -offset), self._opacity_effect.opacity(), 0.0, 125, QEasingCurve.Type.InCubic)

    def _start_animation(self, start, end, start_opacity, end_opacity, duration, easing):
        self._move_animation.setDuration(duration)
        self._move_animation.setStartValue(start)
        self._move_animation.setEndValue(end)
        self._move_animation.setEasingCurve(easing)
        self._fade_animation.setDuration(duration)
        self._fade_animation.setStartValue(start_opacity)
        self._fade_animation.setEndValue(end_opacity)
        self._fade_animation.setEasingCurve(easing)
        self._animation.start()

    def _finish_animation(self):
        if not self._closing:
            self._opacity_effect.setOpacity(1.0)
            self._opacity_effect.setEnabled(False)
            return
        if self._filter_installed:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            self._filter_installed = False
        callback = self._on_closed
        self._on_closed = None
        self.hide()
        self.closed.emit()
        self.deleteLater()
        if callback is not None:
            QTimer.singleShot(0, callback)

    def eventFilter(self, obj, event):
        if obj is self.parentWidget() and event.type() == QEvent.Type.Resize and self.isVisible() and not self._closing:
            self._rest_position = self.anchor_position()
            if self._animation.state() != QAbstractAnimation.State.Running:
                self.move(self._rest_position)
        if obj is self.window() and event.type() == QEvent.Type.WindowDeactivate and self.isVisible() and not self._closing:
            self.dismiss()
        if self.isVisible() and not self._closing and event.type() == QEvent.Type.MouseButtonPress:
            position = event.globalPosition().toPoint()
            if not self.rect().contains(self.mapFromGlobal(position)):
                self.dismiss()
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
            event.accept()
        else:
            super().keyPressEvent(event)

class TimelineBookmarkMenu(EmbeddedActionMenu):
    def __init__(self, timeline, position, bookmark=None):
        super().__init__(timeline, timeline)
        self.timeline = timeline
        self.chart = timeline.beatmap
        self.position = QPoint(position)
        self.view_state = (timeline.current_time, timeline.target_time, timeline.zoom, timeline.target_zoom)
        scale = getattr(timeline.editor, 'global_scale', 1.0)
        self.content_layout.setContentsMargins(6, 6, 6, 6)
        self.content_layout.setSpacing(4)
        actions = (
            (("Create Bookmark", lambda: timeline.create_bookmark(position.x() / scale)),)
            if bookmark is None else (
                ("Delete Bookmark", lambda: timeline.delete_bookmark(bookmark)),
                ("Change Color", lambda: timeline.change_bookmark_color(bookmark)),
            )
        )
        for title, callback in actions:
            button = QPushButton(title, self)
            button.setMinimumWidth(max(110, round(170 * scale)))
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.clicked.connect(lambda checked=False, action=callback: self.dismiss(
                lambda: action() if self.timeline.beatmap is self.chart else None
            ))
            self.content_layout.addWidget(button)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Wheel and self.isVisible() and not self._closing:
            self.dismiss()
        return super().eventFilter(obj, event)

    def anchor_position(self):
        margin = 6
        return QPoint(
            max(margin, min(self.position.x(), self.parentWidget().width() - self.width() - margin)),
            max(margin, min(self.position.y(), self.parentWidget().height() - self.height() - margin)),
        )

    def mousePressEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        event.accept()


class BookmarkPopupRevealEffect(QGraphicsEffect):
    def __init__(self, popup):
        super().__init__(popup)
        self.popup_ref = weakref.ref(popup)

    def draw(self, painter):
        popup = self.popup_ref()
        if popup is None or popup.progress <= 0.0:
            return
        source, offset = self.sourcePixmap(Qt.CoordinateSystem.LogicalCoordinates, QGraphicsEffect.PixmapPadMode.NoPad)
        if source.isNull():
            return
        progress = popup.progress
        size = 24.0 * getattr(popup.timeline.editor, 'global_scale', 1.0)
        origin = popup.origin - QPointF(popup.target_rect.topLeft())
        rect = QRectF(
            (origin.x() - size / 2.0) * (1.0 - progress),
            (origin.y() - size / 2.0) * (1.0 - progress),
            size + (popup.width() - size) * progress,
            size + (popup.height() - size) * progress,
        )
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setOpacity(min(1.0, progress * 2.0))
        painter.drawPixmap(rect, source, QRectF(source.rect()))
        painter.restore()


class TimelineBookmarkPopup(QFrame):
    def __init__(self, timeline, bookmark):
        super().__init__(timeline)
        self.timeline = timeline
        self.bookmark = bookmark
        self.edit_started = False
        self.chart = timeline.beatmap
        self.view_state = (timeline.current_time, timeline.target_time, timeline.zoom, timeline.target_zoom)
        self.closing = False
        self.progress = 0.0
        self._animation_active = False
        self._filter_installed = False
        self._routing_wheel = False
        self._style_key = None
        self.setObjectName('BookmarkTextPanel')
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        scale = getattr(timeline.editor, 'global_scale', 1.0)
        layout = QVBoxLayout(self)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        layout.setContentsMargins(round(8 * scale), round(7 * scale), round(8 * scale), round(7 * scale))
        self.input = BookmarkTextEdit(self)
        self.input.setMinimumSize(0, 0)
        self.input.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.input.setPlaceholderText('Click to add bookmark text...')
        self.input.setPlainText(bookmark['text'])
        self.input.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.input.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.input.installEventFilter(self)
        layout.addWidget(self.input)
        self.input.textChanged.connect(self.save_text)
        for widget in (self, *self.findChildren(QWidget)):
            widget.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.reveal_effect = BookmarkPopupRevealEffect(self)
        self.setGraphicsEffect(self.reveal_effect)
        self.hover_timer = QTimer(self)
        self.hover_timer.setInterval(120)
        self.hover_timer.timeout.connect(self.check_hover)
        self.reposition()
        self.show()
        self.raise_()
        self.reopen()

    def refresh_style(self):
        scale = getattr(self.timeline.editor, 'global_scale', 1.0)
        brightness = getattr(self.timeline.editor, 'ui_brightness', 60)
        key = (scale, brightness)
        if self._style_key == key:
            return
        self._style_key = key
        surface = get_ui_background_brightness(brightness)
        color = '#171717' if brightness > 180 else '#FFFFFF'
        self.setStyleSheet(scale_stylesheet_dimensions(
            f"QFrame#BookmarkTextPanel {{ background: rgb({surface}, {surface}, {surface}); border: 2px solid white; border-radius: 8px; }}"
            f"QTextEdit {{ background: transparent; border: none; color: {color}; font-size: 10pt; padding: 1px; selection-background-color: #666666; }}"
            "QScrollBar:vertical { width: 6px; background: transparent; margin: 2px 0px; }"
            "QScrollBar::handle:vertical { background: #777777; border-radius: 3px; min-height: 20px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }",
            scale,
        ))

    def reposition(self):
        self.refresh_style()
        scale = getattr(self.timeline.editor, 'global_scale', 1.0)
        point = self.timeline.bookmark_point(self.bookmark) * scale
        width = min(round(220 * scale), max(1, self.timeline.width() - 12))
        height = min(round(108 * scale), max(1, self.timeline.height() - 12))
        self.target_rect = QRect(
            max(6, min(round(point.x() - width / 2), self.timeline.width() - width - 6)),
            max(6, min(round(point.y() - 12 * scale), self.timeline.height() - height - 6)),
            width, height,
        )
        self.origin = point
        if self.geometry() != self.target_rect:
            self.setGeometry(self.target_rect)
        self.reveal_effect.update()

    def animate_expansion(self, progress):
        self.progress = float(progress)
        self.reveal_effect.update()
        self.update()

    def start_animation(self, target):
        self._animation_from = self.progress
        self._animation_to = target
        self._animation_started = time.perf_counter()
        self._animation_duration = max(0.045, (0.18 if target else 0.14) * abs(target - self.progress))
        self._animation_active = True
        self.reveal_effect.setEnabled(True)
        activate_ui_animation(self)
        self.timeline.update()

    def advance_ui_animation(self, now):
        if not self._animation_active:
            return False
        linear = min(1.0, max(0.0, (now - self._animation_started) / self._animation_duration))
        eased = linear ** 3 if self.closing else 1.0 - (1.0 - linear) ** 3
        self.animate_expansion(self._animation_from + (self._animation_to - self._animation_from) * eased)
        if linear >= 1.0:
            self._animation_active = False
            if self.closing:
                self.finish_animation()
            else:
                self.reveal_effect.setEnabled(False)
        return self._animation_active

    def reopen(self):
        self.closing = False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        app = QApplication.instance()
        if app is not None and not self._filter_installed:
            app.installEventFilter(self)
            self._filter_installed = True
        self.start_animation(1.0)
        self.hover_timer.start()
        self.raise_()

    def dismiss(self):
        if self.closing:
            return
        self.hover_timer.stop()
        self.input.clearFocus()
        self.closing = True
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.remove_filter()
        self.start_animation(0.0)

    def finish_animation(self):
        if self.closing:
            if getattr(self.timeline, '_closing_bookmark_popup', None) is self:
                self.timeline._closing_bookmark_popup = None
            self.hide()
            self.deleteLater()

    def remove_filter(self):
        app = QApplication.instance()
        if app is not None and self._filter_installed:
            app.removeEventFilter(self)
            self._filter_installed = False

    def check_hover(self):
        if self.chart is not self.timeline.beatmap or not any(item is self.bookmark for item in self.chart.bookmarks):
            self.timeline.close_bookmark_popup()
            return
        if not self.rect().contains(self.mapFromGlobal(QCursor.pos())) and not self.input.hasFocus() and not self.input.sc_drag_pressed:
            self.timeline.close_bookmark_popup()

    def hideEvent(self, event):
        self.hover_timer.stop()
        self._animation_active = False
        ACTIVE_UI_ANIMATIONS.discard(self)
        self.remove_filter()
        super().hideEvent(event)

    def save_text(self):
        if self.chart is not self.timeline.beatmap or self.closing:
            return
        value = self.input.toPlainText()
        if value == self.bookmark['text']:
            return
        if not self.edit_started:
            self.timeline.save_undo_state()
            self.edit_started = True
        self.bookmark['text'] = value
        self.timeline.bookmarks_changed()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.ContextMenu and (obj is self or isinstance(obj, QWidget) and self.isAncestorOf(obj)):
            event.accept()
            return True
        if event.type() == QEvent.Type.Wheel and not self.closing and not self._routing_wheel:
            inside = self.rect().contains(self.mapFromGlobal(event.globalPosition().toPoint()))
            if inside:
                self.scroll_text(event)
                return True
            self.timeline.close_bookmark_popup()
        if obj is self.input:
            if event.type() == QEvent.Type.FocusIn:
                self.edit_started = False
            elif event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self.input.clearFocus()
                self.timeline.close_bookmark_popup()
                self.timeline.setFocus()
                return True
            elif event.type() == QEvent.Type.KeyPress:
                if event.key() in (Qt.Key.Key_Z, Qt.Key.Key_Y) and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                    self.edit_started = False
        return super().eventFilter(obj, event)

    def mousePressEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        event.accept()

    def scroll_text(self, event):
        self._routing_wheel = True
        try:
            self.input.wheelEvent(event)
        finally:
            self._routing_wheel = False
        event.accept()

    def wheelEvent(self, event):
        self.scroll_text(event)


class SidebarTabsLayout(QHBoxLayout):
    def setGeometry(self, rect):
        super().setGeometry(rect)
        bottom_margin = max(0, self.contentsMargins().bottom())
        for index in range(self.count()):
            widget = self.itemAt(index).widget()
            if widget is not None:
                geometry = widget.geometry()
                geometry.setHeight(geometry.height() + bottom_margin)
                widget.setGeometry(geometry)

class ElidedPathLabel(QLabel):
    def __init__(self, text="", parent=None):
        super().__init__(parent)
        self._full_text = ""
        self.setWordWrap(False)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setText(text)

    def setText(self, text):
        self._full_text = str(text)
        self.setToolTip(self._full_text if self._full_text not in ("No Folder Selected", "No project loaded") else "")
        self.update_elision()

    def update_elision(self):
        available_width = max(0, self.contentsRect().width())
        metrics = self.fontMetrics()
        if metrics.horizontalAdvance(self._full_text) <= available_width:
            text = self._full_text
        else:
            text = metrics.elidedText(self._full_text, Qt.TextElideMode.ElideMiddle, max(0, available_width - metrics.horizontalAdvance(".")))
            text = text.replace("\u2026", "..")
        QLabel.setText(self, text)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_elision()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self.update_elision()

class SidebarTabButton(AnimatedPushButton):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setObjectName("SidebarTabButton")
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet("QPushButton#SidebarTabButton { background: transparent; border: none; }")
        self.setProperty("noShadow", True)
        self._press_offset = 0.0
        self._press_animation = QVariantAnimation(self)
        self._press_animation.setDuration(90)
        self._press_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._press_animation.valueChanged.connect(self._set_press_offset)
        self._release_animation = QVariantAnimation(self)
        self._release_animation.setDuration(240)
        self._release_animation.valueChanged.connect(self._set_press_offset)
        self.pressed.connect(self._animate_press)
        self.released.connect(self._animate_release)

    def _set_press_offset(self, value):
        self._press_offset = float(value)
        self.update()

    def _animate_press(self):
        self._release_animation.stop()
        self._press_animation.stop()
        self._press_animation.setStartValue(self._press_offset)
        self._press_animation.setEndValue(6.0 * widget_ui_scale(self))
        self._press_animation.start()

    def _animate_release(self):
        self._press_animation.stop()
        self._release_animation.stop()
        scale = widget_ui_scale(self)
        self._release_animation.setStartValue(self._press_offset)
        self._release_animation.setKeyValueAt(0.58, -2.0 * scale)
        self._release_animation.setKeyValueAt(0.82, 0.5 * scale)
        self._release_animation.setEndValue(0.0)
        self._release_animation.start()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5 + self._press_offset, -0.5, 0.5 + self._press_offset)
        radius = min(14.0 * widget_ui_scale(self), rect.width() * 0.25, rect.height() * 0.5)
        shape = QPainterPath()
        shape.moveTo(rect.left(), rect.bottom())
        shape.lineTo(rect.left(), rect.top() + radius)
        shape.quadTo(rect.left(), rect.top(), rect.left() + radius, rect.top())
        shape.lineTo(rect.right() - radius, rect.top())
        shape.quadTo(rect.right(), rect.top(), rect.right(), rect.top() + radius)
        shape.lineTo(rect.right(), rect.bottom())
        shape.closeSubpath()
        brightness = widget_ui_brightness(self)
        hover = min(255, brightness + 22)
        pressed = max(0, brightness - 18)
        disabled = max(0, brightness - 15)
        if not self.isEnabled():
            fill = QColor(disabled, disabled, disabled)
            text_color = '#777777' if brightness > 180 else UI_THEME['text_disabled']
        elif self.isChecked():
            fill = UI_THEME['accent_pressed'] if self.isDown() else UI_THEME['accent_hover'] if self.underMouse() else UI_THEME['accent']
            text_color = '#ffffff'
        else:
            value = pressed if self.isDown() else hover if self.underMouse() else brightness
            fill = QColor(value, value, value)
            text_color = '#171717' if brightness > 180 else UI_THEME['text_primary']
        painter.fillPath(shape, QColor(fill))
        overlay_strength = min(1.0, self._hover_progress * 0.16 + self._action_pulse * 0.62) if self.isEnabled() else 0.0
        if overlay_strength > 0.001:
            overlay = QColor(255, 255, 255)
            overlay.setAlpha(int(round(255 * overlay_strength)))
            painter.fillPath(shape, overlay)
        painter.setPen(QColor(text_color))
        painter.setFont(self.font())
        painter.drawText(self.rect().translated(0, int(round(self._press_offset))), Qt.AlignmentFlag.AlignCenter, self.text())

class SidebarGroupBox(QGroupBox):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAutoFillBackground(False)

    def paintEvent(self, event):
        painter = QPainter(self)
        self.paint_background(painter)
        painter.end()

    def paint_background(self, painter):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        outline = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = min(12.0 * widget_ui_scale(self), outline.width() * 0.5, outline.height() * 0.5)
        surface = QColor(255, 255, 255, 8)
        painter.setBrush(surface)
        painter.setPen(QPen(QColor("#555555"), 1.0))
        painter.drawRoundedRect(outline, radius, radius)

class _ToastSecondaryAction(QWidget):
    clicked = pyqtSignal()

    def __init__(self, text, parent):
        super().__init__(parent)
        self.label = QLabel(text, self)
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hovered = False
        self.pressed = False
        self.hover_color = QColor(255, 255, 255, 70)
        self.pressed_color = QColor(0, 0, 0, 28)
        self.radius = 6
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def text(self):
        return self.label.text()

    def resizeEvent(self, event):
        self.label.setGeometry(self.rect())
        super().resizeEvent(event)

    def enterEvent(self, event):
        self.hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hovered = False
        self.pressed = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.pressed = True
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            activate = self.pressed and self.rect().contains(event.position().toPoint())
            self.pressed = False
            self.update()
            if activate:
                self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        if self.hovered:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.pressed_color if self.pressed else self.hover_color)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), self.radius, self.radius)
            painter.end()

class _ToastMotionEffect(QGraphicsEffect):
    def __init__(self, parent):
        super().__init__(parent)
        self.rotation = 0.0

    def set_motion(self, rotation):
        rotation = float(rotation)
        if rotation == self.rotation:
            return
        self.rotation = rotation
        self.updateBoundingRect()
        self.update()

    def rotation_transform(self, rect):
        center = rect.center()
        transform = QTransform()
        transform.translate(center.x(), center.y())
        transform.rotate(self.rotation)
        transform.translate(-center.x(), -center.y())
        return transform

    def boundingRectFor(self, rect):
        return self.rotation_transform(rect).mapRect(rect).adjusted(-2.0, -2.0, 2.0, 2.0)

    def draw(self, painter):
        if abs(self.rotation) < 0.001:
            self.drawSource(painter)
            return
        source, offset = self.sourcePixmap(Qt.CoordinateSystem.LogicalCoordinates, QGraphicsEffect.PixmapPadMode.NoPad)
        if source.isNull():
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setWorldTransform(self.rotation_transform(self.sourceBoundingRect()), True)
        painter.drawPixmap(offset, source)
        painter.restore()

class _SaveToastEntry(QLabel):
    def __init__(self, parent, owner, created_at, text, duration, background_color=None, on_click=None, persistent=False, closable=False, key=None, on_close=None, reserve_text=None, secondary_text=None, on_secondary_click=None, flingable=True):
        super().__init__(text, parent)
        self.owner = owner
        self.created_at = created_at
        self.persistent = bool(persistent)
        self.flingable = bool(flingable)
        self.closable = bool(closable)
        self.close_enabled = bool(closable)
        self.close_visibility_progress = 1.0 if closable else 0.0
        self.close_visibility_target = self.close_visibility_progress
        self.key = key
        self.duration = max(0.5, float(duration if duration is not None else 1.6))
        self.hide_at = math.inf if self.persistent else created_at + self.duration
        self.on_click = on_click
        self.on_close = on_close
        self.reserve_text = str(reserve_text) if reserve_text else None
        self.secondary_button = _ToastSecondaryAction(secondary_text, self) if secondary_text and on_secondary_click else None
        if self.secondary_button is not None:
            self.secondary_button.clicked.connect(on_secondary_click)
        self.current_x = float(parent.width() + 24)
        self.current_y = 4.0
        self.velocity_x = 0.0
        self.velocity_y = 0.0
        self.exiting = False
        self.dragging = False
        self.drag_started = False
        self.drag_start_global = QPointF()
        self.drag_offset_x = 0.0
        self.drag_offset_y = 0.0
        self.drag_samples = []
        self.rotation = 0.0
        self.rotation_velocity = 0.0
        self.fling_direction = 0
        self.motion_effect = _ToastMotionEffect(self)
        self.setGraphicsEffect(self.motion_effect)
        self.close_hover_progress = 0.0
        self.close_hover_target = 0.0
        self.close_pressed = False
        self.progress_value = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setMouseTracking(True)
        if self.on_click:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.set_background_color(background_color)
        self.apply_scale()

    def set_background_color(self, background_color=None):
        if background_color:
            surface_color = QColor(background_color)
            depth_color = surface_color.darker(130)
            luminance = 0.299 * surface_color.red() + 0.587 * surface_color.green() + 0.114 * surface_color.blue()
            text_color = "#111111" if luminance >= 170 else "#FFFFFF"
        else:
            brightness = widget_ui_brightness(self)
            surface = min(255, brightness + 12)
            depth = max(0, surface - int(20 + surface / 10))
            surface_color = QColor(surface, surface, surface)
            depth_color = QColor(depth, depth, depth)
            text_color = "#111111" if surface >= 170 else UI_THEME["text_primary"]
        self.toast_text_color = QColor(text_color)
        self.toast_progress_color = surface_color.lighter(145)
        self.toast_surface_color = surface_color
        self.toast_depth_color = depth_color
        self.toast_text_color_name = text_color
        if hasattr(self, "progress_value"):
            self.apply_scale()
            self.update()

    def apply_scale(self):
        scale = max(0.5, float(getattr(self.parent(), "global_scale", 1.0)))
        top_bottom_padding = max(1, int(round(10 * scale)))
        left_padding = max(1, int(round(24 * scale)))
        right_padding = max(1, int(round((46 if self.closable else 24) * scale)))
        font_size = max(1, int(round(11 * scale)))
        font = QFont(self.font())
        font.setPointSize(font_size)
        font.setBold(True)
        depth_height = max(1, int(round(5 * scale)))
        if self.secondary_button is not None:
            metrics = QFontMetrics(font)
            button_width = metrics.horizontalAdvance(self.secondary_button.text()) + 2 * max(3, int(round(4 * scale)))
            button_height = max(20, metrics.height() + 2 * max(2, int(round(3 * scale))))
            self.secondary_button.setFixedSize(button_width, button_height)
            self.secondary_button.setFont(font)
            self.secondary_button.label.setFont(font)
            self.secondary_button.label.setStyleSheet(
                f"QLabel {{ background: transparent; color: {self.toast_text_color_name}; border: none; padding: 0px; margin: 0px; }}"
            )
            light_text = self.toast_text_color.red() > 128
            self.secondary_button.hover_color = QColor(255, 255, 255, 70) if light_text else QColor(0, 0, 0, 50)
            self.secondary_button.pressed_color = QColor(0, 0, 0, 28 if light_text else 72)
            self.secondary_button.radius = min(button_height // 2, max(3, int(round(4 * scale))))
            right_padding += button_width + max(8, int(round(10 * scale)))
        self.setStyleSheet(
            f"background-color: transparent; color: {self.toast_text_color_name}; border: none; "
            f"padding: {top_bottom_padding}px {right_padding}px {top_bottom_padding + depth_height}px {left_padding}px; "
            f"font-size: {font_size}pt; font-weight: 700;"
        )
        self.setFont(font)
        self.adjustSize()
        reserve_width = 0
        if self.reserve_text:
            reserve_width = QFontMetrics(self.font()).horizontalAdvance(self.reserve_text) + left_padding + right_padding
        target_width = max(int(round(270 * scale)), reserve_width, self.sizeHint().width())
        self.setMinimumWidth(target_width)
        target_height = max(1, int(round(58 * scale)))
        if self.secondary_button is not None:
            target_height = max(target_height, self.secondary_button.height() + 2 * max(2, int(round(8 * scale))))
        self.setFixedHeight(target_height)
        self.resize(target_width, self.height())
        if self.secondary_button is not None:
            action_start = self.width() - right_padding
            action_end = self.close_button_rect().left() if self.closable else self.width() - left_padding
            button_x = int(round((action_start + action_end - self.secondary_button.width()) / 2))
            button_y = (self.height() - depth_height - self.secondary_button.height()) // 2
            self.secondary_button.move(button_x, button_y)

    def close_button_rect(self):
        scale = max(0.5, float(getattr(self.parent(), "global_scale", 1.0)))
        size = max(22, int(round(27 * scale)))
        margin = max(2, int(round(3 * scale)))
        return QRectF(self.width() - margin - size, margin, size, size)

    def paintEvent(self, event):
        scale = max(0.5, float(getattr(self.parent(), "global_scale", 1.0)))
        depth_height = max(1, int(round(5 * scale)))
        toast_radius = max(1, int(round(8 * scale)))
        toast_shape = QPainterPath()
        toast_shape.addRoundedRect(QRectF(self.rect()), toast_radius, toast_radius)
        background_painter = QPainter(self)
        background_painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        background_painter.setPen(Qt.PenStyle.NoPen)
        background_painter.setBrush(self.toast_depth_color)
        background_painter.drawPath(toast_shape)
        background_painter.save()
        background_painter.setClipRect(QRectF(0, 0, self.width(), self.height() - depth_height))
        background_painter.setBrush(self.toast_surface_color)
        background_painter.drawPath(toast_shape)
        background_painter.restore()
        background_painter.end()
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.progress_value is not None:
            ratio = max(0.0, min(1.0, float(self.progress_value) / 100.0))
            progress_height = depth_height
            progress_rect = QRectF(0, self.height() - depth_height, self.width() * ratio, progress_height)
            painter.save()
            painter.setClipPath(toast_shape)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.toast_progress_color)
            progress_radius = min(progress_height / 2.0, progress_rect.width() / 2.0)
            painter.drawRoundedRect(progress_rect, progress_radius, progress_radius)
            painter.restore()
        visibility = max(0.0, min(1.0, self.close_visibility_progress))
        if not self.closable or visibility <= 0.001:
            painter.end()
            return
        rect = self.close_button_rect()
        hover = max(0.0, min(1.0, self.close_hover_progress))
        if hover > 0.001:
            surface = QColor(self.toast_text_color)
            surface.setAlpha(int(round(38 * hover * visibility)))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(surface)
            painter.drawRoundedRect(rect, 4, 4)
        color = QColor(self.toast_text_color)
        color.setAlpha(int(round((185 + 70 * hover) * visibility)))
        scale = max(0.5, float(getattr(self.parent(), "global_scale", 1.0)))
        pen = QPen(color, max(1.5, 1.7 * scale))
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        inset = rect.width() * 0.32
        painter.drawLine(rect.topLeft() + QPointF(inset, inset), rect.bottomRight() - QPointF(inset, inset))
        painter.drawLine(QPointF(rect.right() - inset, rect.top() + inset), QPointF(rect.left() + inset, rect.bottom() - inset))
        painter.end()

    def advance_close_animation(self, dt):
        previous_hover = self.close_hover_progress
        previous_visibility = self.close_visibility_progress
        step = min(1.0, dt / 0.10)
        self.close_hover_progress += (self.close_hover_target - self.close_hover_progress) * step
        visibility_step = min(1.0, dt / 0.16)
        self.close_visibility_progress += (self.close_visibility_target - self.close_visibility_progress) * visibility_step
        if abs(self.close_hover_progress - previous_hover) > 0.001 or abs(self.close_visibility_progress - previous_visibility) > 0.001:
            self.update()

    def set_close_available(self, available):
        self.close_enabled = bool(available)
        self.close_visibility_target = 1.0 if available else 0.0
        if not available:
            self.close_pressed = False
            self.close_hover_target = 0.0
        activate_ui_animation(self.owner)
        self.update()

    def set_progress(self, value):
        self.progress_value = None if value is None else max(0, min(100, int(value)))
        self.update()

    def set_message(self, text):
        self.setText(str(text))
        self.update()

    def set_action(self, callback):
        self.on_click = callback
        cursor = Qt.CursorShape.PointingHandCursor if callback else Qt.CursorShape.ArrowCursor
        self.setCursor(cursor)

    def visual_geometry(self):
        return self.motion_effect.boundingRect().translated(QPointF(self.pos())).toAlignedRect()

    def left_drag_progress(self):
        anchor_x = float(max(12, self.parent().width() - self.width() - 24))
        return max(0.0, (anchor_x - self.current_x) / max(1, self.width()))

    def update_drag(self, position, now):
        delta = position - self.drag_start_global
        scale = max(0.5, float(getattr(self.parent(), "global_scale", 1.0)))
        if abs(delta.x()) + abs(delta.y()) >= 5.0 * scale:
            self.drag_started = True
        if self.drag_started:
            horizontal_resistance = max(160.0 * scale, self.width() * 0.75)
            self.drag_offset_x = horizontal_resistance * math.asinh(delta.x() * 0.65 / horizontal_resistance)
            vertical_resistance = 96.0 * scale
            self.drag_offset_y = vertical_resistance * math.asinh(delta.y() * 0.4 / vertical_resistance)
        self.drag_samples.append((now, QPointF(position)))
        while len(self.drag_samples) > 2 and self.drag_samples[0][0] < now - 0.10:
            self.drag_samples.pop(0)

    def try_fling(self):
        if self.exiting or not self.flingable or len(self.drag_samples) < 2 or (self.persistent and not self.close_enabled):
            return False
        started_at, start = self.drag_samples[0]
        ended_at, end = self.drag_samples[-1]
        elapsed = max(0.001, ended_at - started_at)
        velocity = (end - start) / elapsed
        delta = end - self.drag_start_global
        scale = max(0.5, float(getattr(self.parent(), "global_scale", 1.0)))
        far_left = self.left_drag_progress() >= 0.45 and self.drag_offset_x < 0.0
        anchor_x = float(max(12, self.parent().width() - self.width() - 24))
        far_right = self.current_x - anchor_x >= self.width() * 0.45 and self.drag_offset_x > 0.0
        flicked = (
            abs(delta.x()) >= 12.0 * scale
            and abs(delta.x()) > abs(delta.y()) * 1.1
            and abs(velocity.x()) >= 600.0 * scale
            and abs(velocity.x()) > abs(velocity.y()) * 1.2
            and delta.x() * velocity.x() > 0.0
        )
        if not far_left and not far_right and not flicked:
            return False
        self.fling_direction = -1 if far_left or (not far_right and velocity.x() < 0.0) else 1
        self.exiting = True
        self.close_enabled = False
        if self.fling_direction < 0:
            exit_speed = max(0.0, -velocity.x()) * 0.4
            self.velocity_x = -min(1800.0 * scale, max(700.0 * scale, exit_speed))
            self.velocity_y = 650.0 * scale + max(-250.0 * scale, min(250.0 * scale, velocity.y() * 0.25))
            self.rotation_velocity = -65.0
        else:
            self.velocity_x = max(0.0, self.velocity_x)
            self.velocity_y = 0.0
            self.rotation = 0.0
            self.rotation_velocity = 0.0
        if self.secondary_button is not None:
            self.secondary_button.setEnabled(False)
        play_exit_sound = getattr(self.parent(), "play_toast_exit_sound", None)
        if callable(play_exit_sound):
            play_exit_sound()
        if self.on_close:
            self.on_close()
        return True

    def mousePressEvent(self, event):
        if self.close_enabled and event.button() == Qt.MouseButton.LeftButton and self.close_button_rect().contains(event.position()):
            self.close_pressed = True
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and not self.exiting:
            self.dragging = True
            self.drag_started = False
            self.raise_()
            self.drag_start_global = event.globalPosition()
            self.drag_offset_x = 0.0
            self.drag_offset_y = 0.0
            self.drag_samples = [(time.perf_counter(), QPointF(self.drag_start_global))]
            self.owner.last_frame = time.perf_counter()
            activate_ui_animation(self.owner)
            event.accept()
            return
        event.accept()

    def mouseMoveEvent(self, event):
        if self.closable:
            hovering_close = self.close_enabled and self.close_button_rect().contains(event.position())
            self.close_hover_target = 1.0 if hovering_close else 0.0
            cursor = Qt.CursorShape.PointingHandCursor if hovering_close or self.on_click else Qt.CursorShape.ArrowCursor
            self.setCursor(cursor)
            activate_ui_animation(self.owner)
        if self.dragging and event.buttons() & Qt.MouseButton.LeftButton:
            self.update_drag(event.globalPosition(), time.perf_counter())
            if self.drag_started:
                activate_ui_animation(self.owner)
            event.accept()
            return
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.close_pressed:
            self.close_pressed = False
            if self.close_button_rect().contains(event.position()):
                self.close_enabled = False
                self.exiting = True
                self.dragging = False
                if self.on_close:
                    self.on_close()
                activate_ui_animation(self.owner)
            event.accept()
            return
        if event.button() == Qt.MouseButton.LeftButton and self.dragging:
            now = time.perf_counter()
            self.update_drag(event.globalPosition(), now)
            self.dragging = False
            if self.drag_started:
                if not self.try_fling():
                    self.hide_at = math.inf if self.persistent else now + self.duration
            elif self.on_click:
                self.on_click()
                if not self.persistent:
                    self.exiting = True
            self.drag_offset_x = 0.0
            self.drag_offset_y = 0.0
            self.drag_samples = []
            activate_ui_animation(self.owner)
            event.accept()
            return
        event.accept()

    def wheelEvent(self, event):
        event.accept()

    def leaveEvent(self, event):
        self.close_hover_target = 0.0
        self.close_pressed = False
        activate_ui_animation(self.owner)
        super().leaveEvent(event)

class SaveToast(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.entries = []
        self.last_frame = time.perf_counter()

    def invalidate_region(self, rect):
        parent = self.parent()
        dirty = rect.adjusted(-2, -2, 2, 2)
        parent.update(dirty)
        targets = [getattr(parent, 'centralWidget', lambda: None)()]
        targets.extend([
            getattr(parent, 'timeline', None),
            getattr(parent, 'start_screen', None),
            getattr(parent, 'sidebar_vis', None),
        ])
        popup_type = globals().get("ComboBoxPopup")
        if popup_type is not None:
            targets.extend(parent.findChildren(popup_type))
        for target in targets:
            if target is None or not target.isVisible():
                continue
            local_top_left = target.mapFrom(parent, dirty.topLeft())
            target.update(QRect(local_top_left, dirty.size()))
            panel = getattr(target, "panel", None)
            if panel is not None:
                panel.update()
                effect = panel.graphicsEffect()
                if effect is not None and effect.isEnabled():
                    effect.update()

    def show_message(self, text="Beatmap saved", duration=1.6, background_color=None, on_click=None, persistent=False, closable=False, key=None, on_close=None, reserve_text=None, secondary_text=None, on_secondary_click=None, flingable=True):
        now = time.perf_counter()
        if key is not None:
            for existing in self.entries:
                if existing.key == key and not existing.exiting:
                    existing.exiting = True
        entry = _SaveToastEntry(
            self.parent(),
            self,
            now,
            text,
            duration,
            background_color,
            on_click,
            persistent,
            closable,
            key,
            on_close,
            reserve_text,
            secondary_text,
            on_secondary_click,
            flingable,
        )
        entry.move(int(round(entry.current_x)), int(round(entry.current_y)))
        entry.show()
        entry.raise_()
        play_enter_sound = getattr(self.parent(), "play_toast_enter_sound", None)
        if callable(play_enter_sound):
            play_enter_sound()
        self.entries.insert(0, entry)
        self.last_frame = now
        activate_ui_animation(self)
        return entry

    def find_entry(self, key):
        for entry in self.entries:
            if entry.key == key and not entry.exiting:
                return entry
        return None

    def update_scale(self):
        for entry in self.entries:
            entry.apply_scale()
        self.last_frame = time.perf_counter()
        activate_ui_animation(self)

    def advance_ui_animation(self, now):
        if not self.entries:
            return False
        dt = min(0.05, max(0.0, now - self.last_frame))
        self.last_frame = now
        parent = self.parent()
        active_entries = [entry for entry in self.entries if not entry.exiting]
        for entry in active_entries:
            if now >= entry.hide_at and not entry.dragging:
                entry.exiting = True
                play_exit_sound = getattr(parent, "play_toast_exit_sound", None)
                if callable(play_exit_sound):
                    play_exit_sound()
        active_entries = [entry for entry in self.entries if not entry.exiting]
        active_index = {entry: index for index, entry in enumerate(active_entries)}
        top_margin = max(12, int(round(22 * getattr(parent, "global_scale", 1.0))))
        spacing = max(6, int(round(10 * getattr(parent, "global_scale", 1.0))))
        retained = []
        for entry in self.entries:
            entry.advance_close_animation(dt)
            old_geometry = entry.visual_geometry()
            if entry.fling_direction < 0:
                horizontal_damping = math.exp(-3.5 * dt)
                entry.current_x += entry.velocity_x * (1.0 - horizontal_damping) / 3.5
                entry.velocity_x *= horizontal_damping
                gravity = 6500.0 * max(0.5, float(getattr(parent, "global_scale", 1.0)))
                entry.current_y += entry.velocity_y * dt + 0.5 * gravity * dt * dt
                entry.velocity_y += gravity * dt
                entry.rotation += entry.rotation_velocity * dt
            else:
                anchor_x = float(max(12, parent.width() - entry.width() - 24))
                if entry.exiting:
                    target_x = float(parent.width() + entry.width() + 24)
                    target_y = entry.current_y
                else:
                    target_x = anchor_x + entry.drag_offset_x
                    target_y = float(top_margin + active_index[entry] * (entry.height() + spacing)) + entry.drag_offset_y
                stiffness = 600.0 if entry.dragging else 250.0
                damping = math.exp(-(28.0 if entry.dragging else 17.0) * dt)
                entry.velocity_x += (target_x - entry.current_x) * stiffness * dt
                entry.velocity_y += (target_y - entry.current_y) * stiffness * dt
                horizontal_damping = 38.0 if entry.dragging else (17.0 if entry.exiting else 24.0)
                entry.velocity_x *= math.exp(-horizontal_damping * dt)
                entry.velocity_y *= damping
                entry.current_x += entry.velocity_x * dt
                entry.current_y += entry.velocity_y * dt
                target_rotation = 0.0
                if entry.dragging and entry.drag_started:
                    target_rotation = max(-24.0, min(0.0, (entry.current_x - anchor_x) / max(1, entry.width()) * 18.0))
                entry.rotation_velocity += (target_rotation - entry.rotation) * 250.0 * dt
                entry.rotation_velocity *= math.exp(-17.0 * dt)
                entry.rotation += entry.rotation_velocity * dt
                if abs(entry.rotation) < 0.01 and abs(entry.rotation_velocity) < 0.1 and target_rotation == 0.0:
                    entry.rotation = 0.0
                    entry.rotation_velocity = 0.0
            entry.motion_effect.set_motion(entry.rotation)
            entry.move(int(round(entry.current_x)), int(round(entry.current_y)))
            geometry = entry.visual_geometry()
            self.invalidate_region(old_geometry.united(geometry))
            entry.raise_()
            outside = (
                geometry.right() < -8
                or geometry.left() > parent.width() + 8
                or geometry.bottom() < -8
                or geometry.top() > parent.height() + 8
            )
            if entry.fling_direction < 0:
                outside = geometry.top() > parent.height() + 8
            if entry.exiting and outside:
                self.invalidate_region(geometry)
                entry.hide()
                entry.deleteLater()
            else:
                retained.append(entry)
        for entry in retained:
            if entry.dragging:
                entry.raise_()
        self.entries = retained
        return bool(self.entries)

class CleanDoubleSpinBox(QDoubleSpinBox):
    def focusInEvent(self, e):
        super().focusInEvent(e)
        if e.reason() == Qt.FocusReason.MouseFocusReason and not self.isReadOnly():
            QTimer.singleShot(0, self.selectAll)

    def wheelEvent(self, e: QWheelEvent):
        super().wheelEvent(e)
        self.lineEdit().deselect()
    def contextMenuEvent(self, e):
        pass

class BeatmapOverviewScrollBar(QScrollBar):
    wheelScrolled = pyqtSignal(float)

    def __init__(self, orientation, parent=None):
        super().__init__(orientation, parent)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.set_ui_scale(widget_ui_scale(self))
        self.setMouseTracking(True)
        self.direct_dragging = False
        self._drag_x = 0.0
        self._last_global_x = 0.0
        self._zoom_anchor_x = 0.0
        self._zoom_anchor_y = 0.0
        self._zoom_last_global_y = 0.0
        self._zoom_dragging = False
        self._zoom_cursor_hidden = False
        self._zoom_pressed_keys = set()
        self._normal_relative_drag = False
        self._pan_origin_x = 0.0
        self._pan_origin_value = 0
        self._pan_per_pixel = 0.0
        application = QApplication.instance()
        if application is not None:
            application.applicationStateChanged.connect(self.on_application_state_changed)
            application.installEventFilter(self)
        self._hovered = False
        self._timeline = None
        self._overview_layout_key = None
        self._overview_objects = {}
        self._overview_points = {}
        self._overview_lines = {}
        self._overview_diagonals = {}
        self._overview_diagonal_buckets = {}
        self._overview_pixmap = None
        self._playback_paint_suspended = False
        self._last_playback_handle_rect = None

    def set_playback_paint_suspended(self, suspended):
        if not suspended:
            self.sync_playback_value()
        self._playback_paint_suspended = bool(suspended)
        self._last_playback_handle_rect = None
        self.update()

    def sync_playback_value(self):
        if self._playback_paint_suspended and self._timeline is not None:
            with QSignalBlocker(self):
                self.setValue(int(self._timeline.current_time))

    def refresh_playback_handle(self):
        if not self._playback_paint_suspended or self.direct_dragging:
            return
        handle = self.handle_rect()
        previous = self._last_playback_handle_rect
        scale = self.devicePixelRatioF()
        if previous is not None and previous.size() == handle.size() and round(previous.left() * scale) == round(handle.left() * scale):
            return
        self._last_playback_handle_rect = handle
        if previous is None:
            self.update()
        else:
            self.update(previous.united(handle).toAlignedRect().adjusted(-2, -2, 2, 2))

    def set_ui_scale(self, scale):
        self._ui_scale = max(0.1, float(scale))
        self.setFixedHeight(max(20, int(round(48 * self._ui_scale))))
        if hasattr(self, '_overview_layout_key'):
            self.invalidate_overview()

    def set_timeline(self, timeline):
        self._timeline = timeline
        self.invalidate_overview()

    def invalidate_overview(self):
        self._overview_layout_key = None
        self._overview_objects = {}
        self._overview_points = {}
        self._overview_lines = {}
        self._overview_diagonals = {}
        self._overview_diagonal_buckets = {}
        self._overview_pixmap = None
        self.update()

    def track_rect(self):
        inset = max(1.0, 2.0 * self._ui_scale)
        return QRectF(self.rect()).adjusted(inset, inset, -inset, -inset)

    def handle_rect(self):
        track = self.track_rect()
        available = max(1.0, track.width())
        value_span = self.maximum() - self.minimum()
        if value_span <= 0:
            return QRectF(track)
        visible_fraction = min(1.0, max(0.0, self.pageStep() / max(1.0, float(value_span))))
        handle_width = min(available, max(12.0, 14.0 * self._ui_scale, available * visible_fraction))
        travel = max(0.0, available - handle_width)
        value = self.value()
        if self._playback_paint_suspended and self._timeline is not None and not self.direct_dragging:
            value = max(self.minimum(), min(self.maximum(), self._timeline.current_time))
        progress = (value - self.minimum()) / float(value_span)
        handle_x = track.left() + travel * min(1.0, max(0.0, progress))
        return QRectF(handle_x, track.top(), handle_width, track.height())

    def overview_row(self, obj, type_data=None):
        if obj.is_event or obj.is_freestyle:
            return 2
        if type_data is not None and type_data.get("kind") == "Event":
            return 2
        return {-1: 0, 0: 1, 1: 3, 2: 4}.get(obj.lane, 2)

    def overview_rgba(self, value, fallback):
        color = QColor(value)
        if not color.isValid():
            color = QColor(fallback)
        hue, saturation, lightness, alpha = color.getHsl()
        if hue >= 0 and saturation > 0:
            color.setHsl(hue, max(0, int(round(saturation * 0.65))), lightness, alpha)
        return color.rgba()

    def overview_snapshot(self, obj):
        timeline = self._timeline
        colors = getattr(timeline, "object_colors", {}) if timeline is not None else {}
        type_data = timeline.get_custom_type_data(obj) if timeline is not None and obj.custom_data is not None else None
        row = self.overview_row(obj, type_data)
        end_row = row
        pair_row = -1
        diagonal = False
        line_color = None
        if obj.custom_data is not None:
            if type_data is None or obj.custom_data.missing:
                head_color = self.overview_rgba("#FF2D9A", "#FF2D9A")
            else:
                head_color = self.overview_rgba(type_data.get("color", "#FF4FA3"), "#FF4FA3")
                if type_data.get("kind") == "Note" and type_data.get("length"):
                    line_color = self.overview_rgba(type_data.get("connection_color", "#B52D73"), "#B52D73")
        elif obj.is_event:
            if obj.is_toggle_center:
                event_color = colors.get("toggle_center", "#800080")
            elif obj.is_flip or obj.is_instant_flip:
                event_color = timeline.get_event_flip_colors().get(
                    obj.uid,
                    colors.get("direction_right_event", colors.get("direction_right", "#DB3B6C")),
                )
            else:
                event_color = colors.get("direction_right_event", colors.get("direction_right", "#DB3B6C"))
            head_color = self.overview_rgba(event_color, "#DB3B6C")
        elif obj.is_freestyle:
            head_color = self.overview_rgba(colors.get("freestyle", "#800080"), "#800080")
        elif obj.is_brawl_hold:
            head_color = self.overview_rgba(colors.get("brawl_hold", "#4169E1"), "#4169E1")
            line_color = self.overview_rgba(colors.get("brawl_hold_line", "#2E4A9E"), "#2E4A9E")
        elif obj.is_brawl_spam:
            head_color = self.overview_rgba(colors.get("brawl_spam", "#FF4500"), "#FF4500")
            line_color = self.overview_rgba(colors.get("brawl_spam_line", "#CC3700"), "#CC3700")
        elif obj.is_brawl_final:
            head_color = self.overview_rgba(colors.get("brawl_knockout", "#000000"), "#000000")
        elif obj.is_brawl_hit:
            head_color = self.overview_rgba(colors.get("brawl_hit", "#0064FF"), "#0064FF")
        elif obj.is_spam:
            head_color = self.overview_rgba(colors.get("spam", "#FFA500"), "#FFA500")
            line_color = self.overview_rgba(colors.get("spam_line", "#FF8C00"), "#FF8C00")
            pair_row = {-1: 4, 0: 3, 1: 1, 2: 0}.get(obj.lane, -1)
        elif obj.is_screamer:
            head_color = self.overview_rgba(colors.get("double", "#00FF00"), "#00FF00")
            line_color = self.overview_rgba(colors.get("double_line", "#00C800"), "#00C800")
            end_row = {0: 3, 1: 1, -1: 4, 2: 0}.get(obj.lane, row)
            diagonal = True
        elif obj.is_hold:
            head_color = self.overview_rgba(colors.get("hold", "#FF3232"), "#FF3232")
            line_color = self.overview_rgba(colors.get("hold_line", "#FF5050"), "#FF5050")
        elif obj.is_spike:
            head_color = self.overview_rgba(colors.get("spike", "#e0c61d"), "#e0c61d")
        else:
            head_color = self.overview_rgba(colors.get("note", "#64C8FF"), "#64C8FF")
        end_time = int(obj.end_time)
        if line_color is None or end_time <= obj.time:
            end_time = int(obj.time)
            line_color = 0
        tail_color = head_color
        if obj.is_brawl_hold_knockout or obj.is_brawl_spam_knockout:
            tail_color = self.overview_rgba(colors.get("brawl_knockout", "#000000"), "#000000")
        return (int(obj.time), end_time, row, end_row, pair_row, head_color, line_color, tail_color, diagonal)

    def overview_song_length(self):
        if self._timeline is None:
            return 0.0
        return max(0.0, float(self._timeline.get_visual_song_length()))

    def project_select_active(self):
        editor = getattr(self._timeline, "editor", None)
        start_screen = getattr(editor, "start_screen", None)
        return start_screen is not None and start_screen.isVisible()

    def overview_bin(self, snapshot, width, song_length):
        if width <= 1 or song_length <= 0.0 or self._timeline is None:
            return 0
        visual_time = self._timeline.audio_to_visual_ms(snapshot)
        return max(0, min(width - 1, int(round(visual_time * (width - 1) / song_length))))

    def change_overview_point(self, row, column, rgba, amount):
        key = (row, column)
        color_counts = self._overview_points.get(key)
        if color_counts is None:
            if amount <= 0:
                return
            color_counts = {}
            self._overview_points[key] = color_counts
        count = color_counts.get(rgba, 0) + amount
        if count > 0:
            color_counts[rgba] = count
        else:
            color_counts.pop(rgba, None)
            if not color_counts:
                self._overview_points.pop(key, None)

    def change_overview_diagonal(self, key, amount):
        previous = self._overview_diagonals.get(key, 0)
        current = previous + amount
        if current > 0:
            self._overview_diagonals[key] = current
        else:
            self._overview_diagonals.pop(key, None)
        if previous <= 0 < current:
            first = min(key[0], key[2]) // 128
            last = max(key[0], key[2]) // 128
            for bucket in range(first, last + 1):
                self._overview_diagonal_buckets.setdefault(bucket, set()).add(key)
        elif previous > 0 >= current:
            first = min(key[0], key[2]) // 128
            last = max(key[0], key[2]) // 128
            for bucket in range(first, last + 1):
                entries = self._overview_diagonal_buckets.get(bucket)
                if entries is not None:
                    entries.discard(key)
                    if not entries:
                        self._overview_diagonal_buckets.pop(bucket, None)

    def change_overview_snapshot(self, snapshot, amount):
        if self._overview_layout_key is None:
            return None
        width = self._overview_layout_key[1]
        song_length = self._overview_layout_key[4]
        start_time, end_time, row, end_row, pair_row, head_color, line_color, tail_color, diagonal = snapshot
        start_column = self.overview_bin(start_time, width, song_length)
        self.change_overview_point(row, start_column, head_color, amount)
        if pair_row >= 0:
            self.change_overview_point(pair_row, start_column, head_color, amount)
        first = start_column
        last = start_column
        if line_color:
            end_column = self.overview_bin(end_time, width, song_length)
            line_start = min(start_column, end_column)
            line_end = max(start_column, end_column)
            if diagonal:
                diagonal_key = (start_column, row, end_column, end_row, line_color)
                self.change_overview_diagonal(diagonal_key, amount)
            else:
                line_rows = (row, pair_row) if pair_row >= 0 else (row,)
                for line_row in line_rows:
                    line_key = (line_row, line_color)
                    line_counts = self._overview_lines.get(line_key)
                    if line_counts is None and amount > 0:
                        line_counts = np.zeros(width, dtype=np.uint32)
                        self._overview_lines[line_key] = line_counts
                    if line_counts is not None:
                        if amount > 0:
                            line_counts[line_start:line_end + 1] += amount
                        else:
                            active = line_counts[line_start:line_end + 1]
                            np.subtract(active, 1, out=active, where=active > 0)
                            if not np.any(line_counts):
                                self._overview_lines.pop(line_key, None)
            self.change_overview_point(end_row, end_column, tail_color, amount)
            if pair_row >= 0:
                self.change_overview_point(pair_row, end_column, tail_color, amount)
            first = min(first, line_start)
            last = max(last, line_end)
        return first, last

    def draw_overview_row(self, painter, row, first, last, draw_lines=True, draw_points=True):
        if first > last:
            return
        y = self.height() * (0.16, 0.34, 0.5, 0.66, 0.84)[row]
        if draw_lines:
            for (line_row, rgba), counts in self._overview_lines.items():
                if line_row != row:
                    continue
                mask = counts[first:last + 1] > 0
                if not np.any(mask):
                    continue
                padded = np.empty(mask.size + 2, dtype=np.bool_)
                padded[0] = False
                padded[-1] = False
                padded[1:-1] = mask
                transitions = np.flatnonzero(padded[1:] != padded[:-1])
                color = QColor.fromRgba(rgba)
                color.setAlpha(min(230, color.alpha()))
                painter.setPen(QPen(color, max(0.8, 1.6 * self._ui_scale), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                for start, end in zip(transitions[::2], transitions[1::2]):
                    painter.drawLine(QPointF(first + start + 0.5, y), QPointF(first + end - 0.5, y))
        if not draw_points:
            return
        points_by_color = {}
        for column in range(first, last + 1):
            color_counts = self._overview_points.get((row, column))
            if not color_counts:
                continue
            rgba = max(color_counts.items(), key=lambda item: (item[1], item[0]))[0]
            points_by_color.setdefault(rgba, []).append(QPointF(float(column) + 0.5, y))
        for rgba, points in points_by_color.items():
            color = QColor.fromRgba(rgba)
            color.setAlpha(min(240, color.alpha()))
            painter.setPen(QPen(color, max(1.0, 2.6 * self._ui_scale), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawPoints(QPolygonF(points))

    def draw_overview_diagonals(self, painter, first, last):
        row_positions = (0.16, 0.34, 0.5, 0.66, 0.84)
        paths = {}
        diagonal_keys = set()
        for bucket in range(max(0, first // 128), max(0, last // 128) + 1):
            diagonal_keys.update(self._overview_diagonal_buckets.get(bucket, ()))
        for start_column, start_row, end_column, end_row, rgba in diagonal_keys:
            count = self._overview_diagonals.get((start_column, start_row, end_column, end_row, rgba), 0)
            if count <= 0 or max(start_column, end_column) < first or min(start_column, end_column) > last:
                continue
            path = paths.get(rgba)
            if path is None:
                path = QPainterPath()
                paths[rgba] = path
            path.moveTo(float(start_column) + 0.5, self.height() * row_positions[start_row])
            path.lineTo(float(end_column) + 0.5, self.height() * row_positions[end_row])
        for rgba, path in paths.items():
            color = QColor.fromRgba(rgba)
            color.setAlpha(min(230, color.alpha()))
            painter.setPen(QPen(color, max(0.8, 1.6 * self._ui_scale), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

    def repaint_overview_region(self, region):
        if self._overview_pixmap is None:
            return False
        if region is None:
            return True
        painter = QPainter(self._overview_pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        width = self._overview_layout_key[1]
        first, last = region
        clip = QRectF(float(first) - 2.2, 0.0, float(last - first) + 4.4, float(self.height()))
        painter.setClipRect(clip)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        painter.fillRect(clip, Qt.GlobalColor.transparent)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        draw_first = max(0, int(math.floor(clip.left() - 2.0)))
        draw_last = min(width - 1, int(math.ceil(clip.right() + 2.0)))
        for row in range(5):
            self.draw_overview_row(painter, row, draw_first, draw_last, draw_points=False)
        self.draw_overview_diagonals(painter, draw_first, draw_last)
        for row in range(5):
            self.draw_overview_row(painter, row, draw_first, draw_last, draw_lines=False)
        painter.end()
        return True

    def sync_objects(self, changed_objects, present_uids):
        if self._overview_layout_key is None:
            self.update()
            return
        region = None
        for obj in changed_objects:
            previous = self._overview_objects.pop(obj.uid, None)
            if previous is not None:
                bounds = self.change_overview_snapshot(previous, -1)
                if bounds is not None:
                    region = bounds if region is None else (min(region[0], bounds[0]), max(region[1], bounds[1]))
            if obj.uid in present_uids:
                current = self.overview_snapshot(obj)
                self._overview_objects[obj.uid] = current
                bounds = self.change_overview_snapshot(current, 1)
                if bounds is not None:
                    region = bounds if region is None else (min(region[0], bounds[0]), max(region[1], bounds[1]))
        if not self.repaint_overview_region(region):
            self._overview_pixmap = None
        self.update()

    def rebuild_overview(self, layout_key):
        timeline = self._timeline
        width = layout_key[1]
        previous_layout_key = self._overview_layout_key
        previous_objects = self._overview_objects
        self._overview_points = {}
        self._overview_diagonals = {}
        self._overview_diagonal_buckets = {}
        line_differences = {}
        self._overview_layout_key = layout_key
        if timeline is not None and timeline.beatmap is not None:
            song_length = layout_key[4]
            objects = timeline.beatmap.hit_objects
            reuse_snapshots = (
                previous_layout_key is not None
                and previous_layout_key[:3] == layout_key[:3]
                and len(previous_objects) == len(objects)
                and all(obj.uid in previous_objects for obj in objects)
            )
            if reuse_snapshots:
                snapshots = [previous_objects[obj.uid] for obj in objects]
                self._overview_objects = previous_objects
            else:
                snapshots = [self.overview_snapshot(obj) for obj in objects]
                self._overview_objects = {obj.uid: snapshot for obj, snapshot in zip(objects, snapshots)}
            start_times = np.fromiter((snapshot[0] for snapshot in snapshots), dtype=np.float64, count=len(snapshots))
            end_times = np.fromiter((snapshot[1] for snapshot in snapshots), dtype=np.float64, count=len(snapshots))
            if width > 1 and song_length > 0.0 and snapshots:
                column_scale = (width - 1) / song_length
                start_columns = np.clip(np.rint(timeline.audio_to_visual_values(start_times) * column_scale), 0, width - 1).astype(np.int64)
                end_columns = np.clip(np.rint(timeline.audio_to_visual_values(end_times) * column_scale), 0, width - 1).astype(np.int64)
            else:
                start_columns = np.zeros(len(snapshots), dtype=np.int64)
                end_columns = np.zeros(len(snapshots), dtype=np.int64)
            for snapshot, start_column_value, end_column_value in zip(snapshots, start_columns, end_columns):
                start_time, end_time, row, end_row, pair_row, head_color, line_color, tail_color, diagonal = snapshot
                start_column = int(start_column_value)
                self.change_overview_point(row, start_column, head_color, 1)
                if pair_row >= 0:
                    self.change_overview_point(pair_row, start_column, head_color, 1)
                if line_color:
                    end_column = int(end_column_value)
                    line_start = min(start_column, end_column)
                    line_end = max(start_column, end_column)
                    if diagonal:
                        diagonal_key = (start_column, row, end_column, end_row, line_color)
                        self.change_overview_diagonal(diagonal_key, 1)
                    else:
                        line_rows = (row, pair_row) if pair_row >= 0 else (row,)
                        for line_row in line_rows:
                            difference = line_differences.setdefault((line_row, line_color), np.zeros(width + 1, dtype=np.int64))
                            difference[line_start] += 1
                            difference[line_end + 1] -= 1
                    self.change_overview_point(end_row, end_column, tail_color, 1)
                    if pair_row >= 0:
                        self.change_overview_point(pair_row, end_column, tail_color, 1)
        else:
            self._overview_objects = {}
        self._overview_lines = {
            key: np.cumsum(difference[:-1], dtype=np.int64).astype(np.uint32)
            for key, difference in line_differences.items()
        }
        self._overview_pixmap = None

    def ensure_overview(self):
        timeline = self._timeline
        if timeline is not None and timeline.beatmap is not None and hasattr(timeline, "ensure_object_cache"):
            timeline.ensure_object_cache()
        song_length = self.overview_song_length()
        layout_key = (
            id(timeline.beatmap) if timeline is not None and timeline.beatmap is not None else None,
            max(1, self.width()),
            max(1, self.height()),
            getattr(timeline, "_waveform_cache_generation", 0) if timeline is not None else 0,
            song_length,
        )
        if self._overview_layout_key != layout_key:
            self.rebuild_overview(layout_key)
        if self._overview_pixmap is not None:
            return
        dpr = max(1.0, float(self.devicePixelRatioF()))
        pixmap = QPixmap(
            max(1, int(math.ceil(self.width() * dpr))),
            max(1, int(math.ceil(self.height() * dpr))),
        )
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        for row in range(5):
            self.draw_overview_row(painter, row, 0, self.width() - 1, draw_points=False)
        self.draw_overview_diagonals(painter, 0, self.width() - 1)
        for row in range(5):
            self.draw_overview_row(painter, row, 0, self.width() - 1, draw_lines=False)
        painter.end()
        self._overview_pixmap = pixmap

    def pointer_value(self, event):
        track = self.track_rect()
        handle = self.handle_rect()
        span = max(1.0, track.width() - handle.width())
        position = event.position().x() - handle.width() / 2.0 - track.left()
        progress = min(1.0, max(0.0, position / span))
        return int(round(self.minimum() + progress * (self.maximum() - self.minimum())))

    def wheelEvent(self, event):
        if self._timeline is None or self.maximum() <= self.minimum():
            event.ignore()
            return
        delta = event.angleDelta().y()
        if delta == 0:
            delta = event.angleDelta().x()
        if delta == 0:
            event.ignore()
            return
        editor = getattr(self._timeline, 'editor', None)
        if getattr(editor, 'current_keybinds', DEFAULT_KEYBINDS).get('invert_scroll', False):
            delta = -delta
        self.wheelScrolled.emit(delta * self.singleStep() * QApplication.wheelScrollLines() / 120.0)
        event.accept()

    def end_drag(self, restore_position=True):
        self.direct_dragging = False
        self.stop_zoom(restore_position)
        self._zoom_dragging = False
        self._normal_relative_drag = False
        if self.isSliderDown():
            self.setSliderDown(False)
        self.update()

    def on_application_state_changed(self, state):
        if state != Qt.ApplicationState.ApplicationActive:
            self._zoom_pressed_keys.clear()
            if self.direct_dragging:
                self.end_drag(False)

    def zoom_binding_active(self, modifiers):
        if self._timeline is None:
            return False
        editor = getattr(self._timeline, 'editor', None)
        binding = getattr(editor, 'current_keybinds', DEFAULT_KEYBINDS).get("zoom_modifier", "Ctrl")
        return check_modifier(modifiers, binding, self._zoom_pressed_keys)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease) and not event.isAutoRepeat():
            modifiers = event.modifiers()
            modifier = {
                Qt.Key.Key_Control: Qt.KeyboardModifier.ControlModifier,
                Qt.Key.Key_Shift: Qt.KeyboardModifier.ShiftModifier,
                Qt.Key.Key_Alt: Qt.KeyboardModifier.AltModifier,
                Qt.Key.Key_Meta: Qt.KeyboardModifier.MetaModifier,
            }.get(event.key(), Qt.KeyboardModifier.NoModifier)
            if event.type() == QEvent.Type.KeyPress:
                self._zoom_pressed_keys.add(event.key())
                modifiers |= modifier
            else:
                self._zoom_pressed_keys.discard(event.key())
                modifiers &= ~modifier
            zoom_mode = self.zoom_binding_active(modifiers)
            if self.direct_dragging and zoom_mode and not self._zoom_dragging:
                position = QCursor.pos()
                self._drag_x = self.mapFromGlobal(position).x()
                self.begin_zoom(position.x())
                self._zoom_dragging = True
                self._normal_relative_drag = False
            elif self.direct_dragging and not zoom_mode and self._zoom_dragging:
                self.stop_zoom()
                self._zoom_dragging = False
                self._drag_x = self.mapFromGlobal(QCursor.pos()).x()
                self.anchor_pan(self._drag_x)
                self._normal_relative_drag = True
        return super().eventFilter(watched, event)

    def anchor_pan(self, x):
        self._pan_origin_x = x
        self._pan_origin_value = self.value()
        self._pan_per_pixel = (self.maximum() - self.minimum()) / max(1.0, self.track_rect().width() - self.handle_rect().width())

    def begin_zoom(self, x):
        self._zoom_anchor_x = x
        self._zoom_anchor_y = self.mapToGlobal(QPoint(0, self.height() // 2)).y()
        if not self._zoom_cursor_hidden:
            QApplication.setOverrideCursor(Qt.CursorShape.BlankCursor)
            self._zoom_cursor_hidden = True
        QCursor.setPos(int(round(self._zoom_anchor_x)), int(round(self._zoom_anchor_y)))
        self._zoom_last_global_y = QCursor.pos().y()

    def stop_zoom(self, restore_position=True):
        if self._zoom_cursor_hidden:
            if restore_position:
                QCursor.setPos(int(round(self._zoom_anchor_x)), int(round(self._zoom_anchor_y)))
            QApplication.restoreOverrideCursor()
            self._zoom_cursor_hidden = False

    def lock_zoom_cursor(self, x, y):
        if abs(x - self._zoom_anchor_x) >= 1.0 or abs(y - self._zoom_anchor_y) >= 1.0:
            QCursor.setPos(int(round(self._zoom_anchor_x)), int(round(self._zoom_anchor_y)))
        self._zoom_last_global_y = QCursor.pos().y()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.sync_playback_value()
            self.direct_dragging = True
            self._drag_x = event.position().x()
            self._last_global_x = event.globalPosition().x()
            self._zoom_dragging = self.zoom_binding_active(event.modifiers())
            self._zoom_last_global_y = event.globalPosition().y()
            self._normal_relative_drag = False
            self.setSliderDown(True)
            if self._zoom_dragging:
                self.begin_zoom(self._last_global_x)
            else:
                self.setValue(self.pointer_value(event))
            event.accept()
            return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        event.accept()

    def mouseMoveEvent(self, event):
        if self.direct_dragging and event.buttons() & Qt.MouseButton.LeftButton:
            x = event.position().x()
            zoom_mode = self.zoom_binding_active(event.modifiers())
            if zoom_mode:
                if not self._zoom_dragging:
                    self.begin_zoom(self._last_global_x)
                    self._normal_relative_drag = False
                    delta_y = 0.0
                else:
                    delta_y = self._zoom_last_global_y - event.globalPosition().y()
                if delta_y:
                    self._timeline.target_zoom = max(0.1, min(10.0, self._timeline.target_zoom * (1.1 ** (delta_y / 20.0))))
                    self._timeline.update()
                self.lock_zoom_cursor(event.globalPosition().x(), event.globalPosition().y())
            else:
                if self._zoom_dragging:
                    self.stop_zoom()
                    self.anchor_pan(self._drag_x)
                    self._normal_relative_drag = True
                if self._normal_relative_drag:
                    self.setValue(int(round(self._pan_origin_value + (x - self._pan_origin_x) * self._pan_per_pixel)))
                else:
                    self.setValue(self.pointer_value(event))
                self._last_global_x = event.globalPosition().x()
                self._zoom_last_global_y = event.globalPosition().y()
                self._drag_x = x
            self._zoom_dragging = zoom_mode
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.direct_dragging and event.button() == Qt.MouseButton.LeftButton:
            self.end_drag()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def hideEvent(self, event):
        if self.direct_dragging:
            self.end_drag(False)
        super().hideEvent(event)

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def resizeEvent(self, event):
        self._overview_layout_key = None
        self._overview_pixmap = None
        super().resizeEvent(event)

    def paintEvent(self, e):
        project_select_active = self.project_select_active()
        if not project_select_active:
            self.ensure_overview()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        brightness = widget_ui_brightness(self)
        background_value = max(0, brightness - 30)
        track = self.track_rect()
        radius = max(3.0, 8.0 * self._ui_scale)
        painter.setPen(QPen(QColor(255, 255, 255, 24), max(0.7, self._ui_scale)))
        painter.setBrush(QColor(background_value, background_value, background_value))
        painter.drawRoundedRect(track, radius, radius)
        if project_select_active:
            painter.end()
            return
        painter.save()
        clip_path = QPainterPath()
        clip_inset = max(0.5, self._ui_scale)
        clip_radius = max(2.5, 7.0 * self._ui_scale)
        clip_path.addRoundedRect(track.adjusted(clip_inset, clip_inset, -clip_inset, -clip_inset), clip_radius, clip_radius)
        painter.setClipPath(clip_path)
        if self._overview_pixmap is not None:
            painter.drawPixmap(0, 0, self._overview_pixmap)
        timeline = self._timeline
        if timeline is not None and timeline.beatmap is not None:
            song_length = self.overview_song_length()
            if song_length > 0:
                for bookmark in timeline.beatmap.bookmarks:
                    x = timeline.audio_to_visual_ms(bookmark['time']) / song_length * max(1, self.width() - 1)
                    x = max(track.left() + clip_inset + 1.0, min(track.right() - clip_inset - 1.0, x))
                    painter.setPen(QPen(QColor(bookmark['color']), max(1.5, 2.0 * self._ui_scale)))
                    painter.drawLine(QPointF(x, track.top()), QPointF(x, track.bottom()))
        painter.restore()
        handle = self.handle_rect()
        accent = QColor(foundation_module.ACCENT_COLOR)
        handle_fill = QColor(accent)
        handle_fill.setAlpha(78 if self._hovered or self.isSliderDown() else 56)
        handle_border = QColor(accent).lighter(135 if self._hovered or self.isSliderDown() else 115)
        handle_border.setAlpha(245)
        painter.setPen(QPen(handle_border, max(1.0, 2.0 * self._ui_scale)))
        painter.setBrush(handle_fill)
        handle_inset = max(0.5, self._ui_scale)
        painter.drawRoundedRect(handle.adjusted(handle_inset, handle_inset, -handle_inset, -handle_inset), clip_radius, clip_radius)
        painter.end()

class CustomTooltipLabel(QLabel):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.opacity_effect = QGraphicsOpacityEffect(self)
        self.opacity_effect.setOpacity(0.0)
        self.setGraphicsEffect(self.opacity_effect)
        self._animation_value = 0.0
        self._animation_start = 0.0
        self._animation_target = 0.0
        self._animation_started = time.perf_counter()
        self._animation_position = QPoint()
        self.update_style()
        self.hide()

    def attach_to_host(self, host):
        if self.parentWidget() is not host or self.isWindow():
            self.hide()
            self.setParent(host, Qt.WindowType.Widget)

    def begin_show(self, position):
        self._animation_position = QPoint(position)
        self._animation_start = self._animation_value
        self._animation_target = 1.0
        self._animation_started = time.perf_counter()
        self.opacity_effect.setOpacity(max(0.0, min(1.0, self._animation_value)))
        self.move(self._animation_position + QPoint(0, int(round(4.0 * (1.0 - self._animation_value)))))
        self.show()
        self.raise_()
        activate_ui_animation(self)

    def begin_hide(self):
        if not self.isVisible():
            return
        self._animation_start = self._animation_value
        self._animation_target = 0.0
        self._animation_started = time.perf_counter()
        activate_ui_animation(self)

    def advance_ui_animation(self, now):
        duration = 0.11 if self._animation_target > self._animation_start else 0.075
        linear = min(1.0, max(0.0, (now - self._animation_started) / duration))
        eased = 1.0 - math.pow(1.0 - linear, 3.0)
        self._animation_value = self._animation_start + (self._animation_target - self._animation_start) * eased
        self.opacity_effect.setOpacity(max(0.0, min(1.0, self._animation_value)))
        self.move(self._animation_position + QPoint(0, int(round(4.0 * (1.0 - self._animation_value)))))
        if linear >= 1.0 and self._animation_target <= 0.0:
            self.hide()
        return linear < 1.0

    def update_style(self):
        self.setStyleSheet(f"""
            QLabel {{
                background-color: {UI_THEME["button_bg"]};
                color: {UI_THEME["text_primary"]};
                border: none;
                border-radius: 0px;
                padding: 5px 8px;
                font-size: 12px;
                font-family: 'Segoe UI', 'Selawik', sans-serif;
            }}
        """)

class CustomTooltipManager(QObject):
    def __init__(self):
        super().__init__()
        self.tooltip = None
        self.current_widget = None
        self.timer = QTimer()
        self.timer.setSingleShot(True)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.show_tooltip)
        
        self.hide_timer = QTimer()
        self.hide_timer.setSingleShot(True)
        self.hide_timer.setInterval(50)
        self.hide_timer.timeout.connect(self.do_hide_tooltip)
        
        self.is_hot = False

    def tooltip_is_visible(self):
        return self.tooltip is not None and not sip.isdeleted(self.tooltip) and self.tooltip.isVisible()

    def ensure_tooltip(self, host):
        if self.tooltip is None or sip.isdeleted(self.tooltip):
            self.tooltip = CustomTooltipLabel(host)
        else:
            self.tooltip.attach_to_host(host)
        return self.tooltip

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.ApplicationDeactivate, QEvent.Type.WindowDeactivate):
            self.hide_timer.stop()
            self.do_hide_tooltip()
            return False
        if isinstance(obj, QWidget):
            evt_type = event.type()
            if evt_type == QEvent.Type.ToolTip:
                return True
            if evt_type == QEvent.Type.Enter:
                if QApplication.instance().property("disable_tooltips"):
                    return False
                tip = obj.toolTip()
                if tip:
                    self.current_widget = obj
                    self.hide_timer.stop()
                    if self.tooltip_is_visible() or self.is_hot:
                        self.show_tooltip()
                    else:
                        self.timer.start()
            elif evt_type == QEvent.Type.Leave:
                if self.current_widget == obj:
                    self.hide_timer.start()
            elif evt_type == QEvent.Type.MouseMove:
                if self.current_widget == obj:
                    tip = obj.toolTip()
                    if tip and not self.tooltip_is_visible():
                        if not self.timer.isActive():
                            self.timer.start()
            elif evt_type in (QEvent.Type.MouseButtonPress, QEvent.Type.Wheel, QEvent.Type.KeyPress, QEvent.Type.Hide):
                self.hide_timer.stop()
                self.do_hide_tooltip()
        return False
        
    def show_tooltip(self):
        if self.current_widget is not None and sip.isdeleted(self.current_widget):
            self.do_hide_tooltip()
            return
        if self.current_widget and self.current_widget.isVisible():
            tip = self.current_widget.toolTip()
            if tip:
                host = self.current_widget.window()
                tooltip = self.ensure_tooltip(host)
                tooltip.update_style()
                tooltip.setText(tip)
                tooltip.adjustSize()
                pos = QCursor.pos() + QPoint(15, 15)
                host_top_left = host.mapToGlobal(QPoint(0, 0))
                host_rect = QRect(host_top_left, host.size())
                if pos.x() + tooltip.width() > host_rect.right() + 1:
                    pos.setX(host_rect.right() - tooltip.width() + 1)
                if pos.y() + tooltip.height() > host_rect.bottom() + 1:
                    pos.setY(pos.y() - tooltip.height() - 30)
                pos.setX(max(host_rect.left(), pos.x()))
                pos.setY(max(host_rect.top(), pos.y()))
                tooltip.begin_show(host.mapFromGlobal(pos))
                self.is_hot = True

    def do_hide_tooltip(self):
        self.timer.stop()
        if self.tooltip is not None and not sip.isdeleted(self.tooltip):
            self.tooltip.begin_hide()
        self.current_widget = None
        self.is_hot = False

class FrameDrivenScrollTimer:
    def __init__(self, owner):
        self.owner = owner
        self.active = False

    def start(self):
        self.active = True
        activate_ui_animation(self.owner)

    def stop(self):
        self.active = False

    def isActive(self):
        return self.active

class SmoothScrollMixin:
    SCROLL_OVERSHOOT_SCALE = 72.0
    DRAG_COAST_TIME = 0.34
    DRAG_STOP_SPEED = 8.0

    def init_smooth_scroll(self):
        self._sc_initialized = False
        if not isinstance(self.verticalScrollBar(), RoundedScrollBar):
            self.setVerticalScrollBar(RoundedScrollBar(Qt.Orientation.Vertical, self))
        if not isinstance(self.horizontalScrollBar(), RoundedScrollBar):
            self.setHorizontalScrollBar(RoundedScrollBar(Qt.Orientation.Horizontal, self))
        if hasattr(self, "setVerticalScrollMode"):
            self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        
        self.sc_target = 0.0
        self.sc_current = 0.0
        self.sc_added_overshoot_max = 0
        self.sc_added_overshoot_min = 0
        self.sc_last_time = time.perf_counter()
        
        self.sc_timer = FrameDrivenScrollTimer(self)

        self.sc_drag_targets = set()
        self.sc_drag_pressed = False
        self.sc_dragging = False
        self.sc_drag_velocity_y = 0.0
        self.sc_coast_velocity_y = None
        self.sc_drag_float_y = 0.0
        
        sb = self.verticalScrollBar()
        if sb:
            self.sc_current = float(sb.value())
            self.sc_target = self.sc_current
            self.sc_ignore_value_change = False
            self.sc_last_native_value = sb.value()
            self.sc_native_minimum = sb.minimum()
            self.sc_native_maximum = sb.maximum()
            sb.valueChanged.connect(self.sc_handle_value_changed)
            sb.rangeChanged.connect(self.sc_handle_range_changed)
            sb.installEventFilter(self)

        self.sc_install_drag_target(self.viewport())
        self._sc_initialized = True

    def advance_ui_animation(self, now):
        if not self.sc_timer.isActive():
            return False
        self.sc_update_scroll()
        return self.sc_timer.isActive()

    def sc_install_drag_target(self, target):
        if target is not None and target not in self.sc_drag_targets:
            self.sc_drag_targets.add(target)
            if isinstance(target, (_QtPushButton, _QtCheckBox, _QtSlider, _QtComboBox)):
                target.setProperty("defer_scroll_control_click", True)
            target.installEventFilter(self)

    def sc_sound_owner(self, control):
        owner = control
        while owner is not None:
            if hasattr(owner, "play_ui_sound"):
                return owner
            owner = owner.parentWidget()
        return None

    def sc_play_confirmed_control_sound(self, control, previous_checked=None):
        owner = self.sc_sound_owner(control)
        if owner is None:
            return
        pan = owner.get_pan_for_widget(control) if hasattr(owner, "get_pan_for_widget") else 0.0
        if isinstance(control, _QtCheckBox):
            if previous_checked is not None and control.isChecked() != previous_checked:
                owner.play_ui_sound("UI Tick On" if control.isChecked() else "UI Tick Off", pan)
        elif isinstance(control, (_QtPushButton, _QtComboBox)):
            if control is getattr(owner, "btn_play", None) or control.property("is_custom_sound_btn"):
                return
            owner.play_ui_sound("UI Click", pan)

    def sc_overshoot_distance(self, distance):
        scale = self.SCROLL_OVERSHOOT_SCALE
        return scale * math.log1p(max(0.0, distance) / scale)

    def sc_raw_overshoot_distance(self, distance):
        scale = self.SCROLL_OVERSHOOT_SCALE
        return scale * math.expm1(max(0.0, distance) / scale)

    def sc_resisted_position(self, position, real_min, real_max):
        if position < real_min:
            return real_min - self.sc_overshoot_distance(real_min - position)
        if position > real_max:
            return real_max + self.sc_overshoot_distance(position - real_max)
        return position

    def sc_raw_position(self, position, real_min, real_max):
        if position < real_min:
            return real_min - self.sc_raw_overshoot_distance(real_min - position)
        if position > real_max:
            return real_max + self.sc_raw_overshoot_distance(position - real_max)
        return position

    def sc_stop_drag_momentum(self):
        self.sc_drag_velocity_y = 0.0
        self.sc_coast_velocity_y = None

    def sc_sample_drag_velocity(self, event):
        previous_time, previous_timestamp, previous_position = self.sc_drag_sample
        now = time.perf_counter()
        timestamp = event.timestamp()
        elapsed = (timestamp - previous_timestamp) / 1000.0 if timestamp and previous_timestamp else now - previous_time
        if elapsed < 0:
            elapsed = now - previous_time
        if elapsed <= 0:
            return
        position = self.sc_drag_float_y
        weight = -math.expm1(-elapsed / 0.025)
        velocity = (position - previous_position) / elapsed
        self.sc_drag_velocity_y += (velocity - self.sc_drag_velocity_y) * weight
        self.sc_drag_sample = (now, timestamp, position)

    def sc_advance_drag_momentum(self, dt, minimum, maximum):
        position = self.sc_current
        velocity = self.sc_coast_velocity_y
        boundary = min(maximum, max(minimum, position))
        displacement = position - boundary
        if displacement:
            spring = 18.0
            amplitude = velocity + spring * displacement
            decay = math.exp(-spring * dt)
            remaining = (displacement + amplitude * dt) * decay
            if remaining * displacement <= 0:
                position, velocity = boundary, 0.0
            else:
                position = boundary + remaining
                velocity = (velocity - spring * amplitude * dt) * decay
        else:
            elapsed = dt / self.DRAG_COAST_TIME
            projected = position - velocity * self.DRAG_COAST_TIME * math.expm1(-elapsed)
            position = self.sc_resisted_position(projected, minimum, maximum)
            overshoot = abs(projected - min(maximum, max(minimum, projected)))
            scale = self.SCROLL_OVERSHOOT_SCALE
            velocity *= math.exp(-elapsed) * (scale / (scale + overshoot))

        boundary = min(maximum, max(minimum, position))
        if abs(velocity) < self.DRAG_STOP_SPEED and abs(position - boundary) < 0.5:
            position = boundary
            self.sc_stop_drag_momentum()
            self.sc_timer.stop()
        else:
            self.sc_coast_velocity_y = velocity
        self.sc_current = self.sc_target = position
        self.sc_apply_scroll_position(position, minimum, maximum)

    def sc_close_child_popups(self):
        for combo in self.findChildren(IgnoreWheelComboBox):
            popup = getattr(combo, '_popup', None)
            if popup is not None and popup.isVisible() and not popup.closing:
                combo.hidePopup()

    def sc_reset_to_native(self):
        if not getattr(self, "_sc_initialized", False):
            return
        sb = self.verticalScrollBar()
        if sb is None:
            return
        self.sc_timer.stop()
        self.sc_stop_drag_momentum()
        real_min = int(sb.minimum() + self.sc_added_overshoot_min)
        real_max = int(sb.maximum() - self.sc_added_overshoot_max)
        if real_max < real_min:
            real_min = sb.minimum()
            real_max = sb.maximum()
        value = max(real_min, min(real_max, sb.value()))
        self.sc_ignore_value_change = True
        sb.setRange(real_min, real_max)
        sb.setValue(value)
        self.sc_ignore_value_change = False
        self.sc_added_overshoot_min = 0
        self.sc_added_overshoot_max = 0
        self.sc_current = float(value)
        self.sc_target = float(value)
        self.sc_drag_float_y = float(value)
        self.sc_last_native_value = value
        self.sc_last_time = time.perf_counter()

    def sc_send_control_press(self, control):
        press_event = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            self.sc_control_press_position,
            self.sc_control_press_global_position,
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            self.sc_control_press_modifiers,
        )
        control.mousePressEvent(press_event)

    def sc_apply_scroll_position(self, position, real_min, real_max):
        scrollbar = self.verticalScrollBar()
        minimum = min(int(real_min), math.floor(position))
        maximum = max(int(real_max), math.ceil(position))
        ignore_changes = self.sc_ignore_value_change
        self.sc_ignore_value_change = True
        try:
            scrollbar.setRange(minimum, maximum)
            self.sc_added_overshoot_min = int(real_min) - minimum
            self.sc_added_overshoot_max = maximum - int(real_max)
            scrollbar.setValue(int(round(position)))
        finally:
            self.sc_ignore_value_change = ignore_changes

    def sc_set_scroll_values(self, x_value, y_value, extend_vertical=False):
        horizontal = self.horizontalScrollBar()
        vertical = self.verticalScrollBar()
        self.sc_ignore_value_change = True
        if horizontal:
            clamped_x = max(float(horizontal.minimum()), min(float(horizontal.maximum()), float(x_value)))
            horizontal.setValue(int(round(clamped_x)))
        if vertical:
            real_min = getattr(self, "sc_drag_real_min_y", float(vertical.minimum()))
            real_max = getattr(self, "sc_drag_real_max_y", float(vertical.maximum()))
            if extend_vertical:
                clamped_y = float(y_value)
                if clamped_y < real_min:
                    effective_min = int(math.floor(clamped_y))
                    vertical.setMinimum(effective_min)
                    self.sc_added_overshoot_min = int(round(real_min - effective_min))
                elif self.sc_added_overshoot_min > 0:
                    vertical.setMinimum(int(round(real_min)))
                    self.sc_added_overshoot_min = 0
                if clamped_y > real_max:
                    effective_max = int(math.ceil(clamped_y))
                    vertical.setMaximum(effective_max)
                    self.sc_added_overshoot_max = int(round(effective_max - real_max))
                elif self.sc_added_overshoot_max > 0:
                    vertical.setMaximum(int(round(real_max)))
                    self.sc_added_overshoot_max = 0
            else:
                clamped_y = max(float(vertical.minimum()), min(float(vertical.maximum()), float(y_value)))
            vertical.setValue(int(round(clamped_y)))
            self.sc_drag_float_y = clamped_y
            self.sc_current = self.sc_drag_float_y
            self.sc_target = self.sc_drag_float_y
            self.sc_last_native_value = vertical.value()
        self.sc_ignore_value_change = False

    def sc_set_drag_values(self, x_value, y_value):
        real_min = self.sc_drag_real_min_y
        real_max = self.sc_drag_real_max_y
        y_value = self.sc_resisted_position(y_value, real_min, real_max)
        self.sc_set_scroll_values(x_value, y_value, True)

    def wheelEvent(self, e: QWheelEvent):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            try:
                super().wheelEvent(e)
            except AttributeError:
                e.ignore()
            return

        delta = e.angleDelta().y()
        pixel_delta = e.pixelDelta().y()
        if delta == 0 and pixel_delta == 0:
            e.ignore()
            return
            
        sb = self.verticalScrollBar()
        if not sb: return
        
        if sb.maximum() == sb.minimum():
            e.ignore()
            return

        self.sc_close_child_popups()
        self.sc_stop_drag_momentum()

        if not self.sc_timer.isActive():
            self.sc_current = float(sb.value())
            self.sc_target = self.sc_current
            self.sc_last_time = time.perf_counter()
            self.sc_timer.start()

        real_min = float(sb.minimum() + self.sc_added_overshoot_min)
        real_max = float(sb.maximum() - self.sc_added_overshoot_max)
        raw_target = self.sc_raw_position(self.sc_target, real_min, real_max)
        wheel_step = getattr(self, 'sc_wheel_step', 120.0)
        raw_target += -float(pixel_delta) if pixel_delta else (-wheel_step if delta > 0 else wheel_step)
        self.sc_target = self.sc_resisted_position(raw_target, real_min, real_max)
        
        e.accept()

    def sc_update_scroll(self):
        sb = self.verticalScrollBar()
        if not sb:
            self.sc_timer.stop()
            return

        current_time = time.perf_counter()
        dt = current_time - self.sc_last_time
        self.sc_last_time = current_time
        
        dt = min(dt, 0.1)
        
        reference_dt = 1.0 / 60.0
        dt_factor = dt / reference_dt

        curr_max = sb.maximum()
        real_max = curr_max - self.sc_added_overshoot_max
        if real_max < 0:
             real_max = curr_max
             self.sc_added_overshoot_max = 0
             
        curr_min = sb.minimum()
        if curr_min < 0:
             real_min = curr_min + self.sc_added_overshoot_min
        else:
             real_min = curr_min
             self.sc_added_overshoot_min = 0

        if self.sc_coast_velocity_y is not None:
            self.sc_advance_drag_momentum(dt, real_min, real_max)
            return

        spring_target = self.sc_target
        if self.sc_target < real_min:
             spring_target = real_min
        elif self.sc_target > real_max:
             spring_target = real_max
        
        spring_alpha = 1.0 - math.pow(0.9, dt_factor)
        if self.sc_target < real_min:
            diff = real_min - self.sc_target
            self.sc_target += diff * spring_alpha
            if abs(self.sc_target - real_min) < 1.0: self.sc_target = real_min
        elif self.sc_target > real_max:
            diff = self.sc_target - real_max
            self.sc_target -= diff * spring_alpha
            if abs(self.sc_target - real_max) < 1.0: self.sc_target = real_max

        diff = self.sc_target - self.sc_current
        
        if abs(diff) < 1.0 and abs(self.sc_target - spring_target) < 1.0:
            self.sc_current = self.sc_target
            self.sc_timer.stop()
        else:
            lerp_alpha = 1.0 - math.pow(0.82, dt_factor)
            self.sc_current += diff * lerp_alpha
        self.sc_apply_scroll_position(self.sc_current, real_min, real_max)

    def sc_handle_value_changed(self, value):
        if not getattr(self, "_sc_initialized", False):
            return
        self.sc_last_native_value = value
        if getattr(self, "sc_ignore_value_change", False):
            return

        self.sc_timer.stop()
        self.sc_stop_drag_momentum()
        self.sc_target = float(value)
        self.sc_current = float(value)
        self.sc_drag_float_y = float(value)

    def sc_handle_range_changed(self, minimum, maximum):
        if not getattr(self, "_sc_initialized", False) or getattr(self, "sc_ignore_value_change", False):
            return
        previous_minimum = self.sc_native_minimum
        previous_maximum = self.sc_native_maximum
        self.sc_native_minimum = minimum
        self.sc_native_maximum = maximum
        self.sc_added_overshoot_min = 0
        self.sc_added_overshoot_max = 0
        if self.sc_timer.isActive() or self.sc_dragging:
            offset = 0.0
            if self.sc_current < previous_minimum:
                offset = minimum - previous_minimum
            elif self.sc_current > previous_maximum:
                offset = maximum - previous_maximum
            self.sc_current += offset
            self.sc_target += offset
            self.sc_drag_float_y = self.sc_current
            if self.sc_drag_pressed:
                self.sc_drag_start_y += offset
                self.sc_drag_raw_start_y += offset
            self.sc_apply_scroll_position(self.sc_current, minimum, maximum)
        else:
            value = max(minimum, min(maximum, self.verticalScrollBar().value()))
            self.sc_handle_value_changed(value)
        self.sc_drag_real_min_y = float(minimum)
        self.sc_drag_real_max_y = float(maximum)

    def sc_resume_spring(self):
        sb = self.verticalScrollBar()
        if sb is None:
            return
        real_min = sb.minimum() + self.sc_added_overshoot_min
        real_max = sb.maximum() - self.sc_added_overshoot_max
        value = float(sb.value())
        if value < real_min or value > real_max:
            self.sc_current = value
            self.sc_target = float(max(real_min, min(real_max, value)))
            self.sc_last_time = time.perf_counter()
            self.sc_timer.start()

    def eventFilter(self, obj, event):
        try:
            if obj in getattr(self, "sc_drag_targets", ()):
                event_type = event.type()
                if isinstance(obj, _QtSlider) and getattr(self, "sc_slider_delegated", False):
                    if event_type == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                        obj.mouseReleaseEvent(event)
                        obj.releaseMouse()
                        owner = self.sc_sound_owner(obj)
                        if owner is not None and hasattr(owner, "last_slider_val"):
                            owner.last_slider_val.pop(id(obj), None)
                        self.sc_slider_delegated = False
                        self.sc_drag_pressed = False
                        self.sc_dragging = False
                        event.accept()
                        return True
                    return False
                if event_type == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                    horizontal = self.horizontalScrollBar()
                    vertical = self.verticalScrollBar()
                    real_min = vertical.minimum() + self.sc_added_overshoot_min if vertical else 0
                    real_max = vertical.maximum() - self.sc_added_overshoot_max if vertical else 0
                    can_scroll_vertical = vertical is not None and vertical.isVisible() and real_max > real_min
                    if not can_scroll_vertical:
                        self.sc_drag_pressed = False
                        self.sc_dragging = False
                        return False
                    self.sc_timer.stop()
                    self.sc_stop_drag_momentum()
                    self.sc_drag_pressed = True
                    self.sc_dragging = False
                    self.sc_drag_press_pos = event.globalPosition()
                    self.sc_drag_start_x = float(horizontal.value()) if horizontal else 0.0
                    self.sc_drag_start_y = float(vertical.value()) if vertical else 0.0
                    self.sc_current = self.sc_drag_start_y
                    self.sc_target = self.sc_drag_start_y
                    self.sc_drag_real_min_y = float(vertical.minimum() + self.sc_added_overshoot_min) if vertical else 0.0
                    self.sc_drag_real_max_y = float(vertical.maximum() - self.sc_added_overshoot_max) if vertical else 0.0
                    self.sc_drag_float_y = self.sc_drag_start_y
                    self.sc_drag_sample = (time.perf_counter(), event.timestamp(), self.sc_drag_float_y)
                    self.sc_drag_raw_start_y = self.sc_raw_position(
                        self.sc_drag_start_y,
                        self.sc_drag_real_min_y,
                        self.sc_drag_real_max_y,
                    )
                    self.sc_control_press_position = QPointF(event.position())
                    self.sc_control_press_global_position = QPointF(event.globalPosition())
                    self.sc_control_press_modifiers = event.modifiers()
                    if isinstance(obj, (_QtPushButton, _QtCheckBox, _QtSlider, _QtComboBox)):
                        if isinstance(obj, _QtSlider):
                            self.sc_slider_delegated = False
                        elif isinstance(obj, (_QtPushButton, _QtCheckBox)):
                            obj.setDown(True)
                        obj.grabMouse()
                        event.accept()
                        return True
                    if isinstance(self, QAbstractItemView) and obj is self.viewport():
                        obj.grabMouse()
                        event.accept()
                        return True
                elif event_type == QEvent.Type.MouseMove and self.sc_drag_pressed and event.buttons() & Qt.MouseButton.LeftButton:
                    position = event.globalPosition()
                    total_delta = position - self.sc_drag_press_pos
                    if not self.sc_dragging:
                        threshold = 3 if getattr(self, "sc_combo_popup", False) else QApplication.startDragDistance()
                        movement = abs(total_delta.y()) if getattr(self, "sc_combo_popup", False) else abs(total_delta.x()) + abs(total_delta.y())
                        if movement < threshold:
                            if isinstance(obj, (_QtPushButton, _QtCheckBox, _QtSlider, _QtComboBox)):
                                event.accept()
                                return True
                            if isinstance(self, QAbstractItemView) and obj is self.viewport():
                                event.accept()
                                return True
                            return False
                        if isinstance(obj, _QtSlider):
                            horizontal_movement = abs(total_delta.x())
                            vertical_movement = abs(total_delta.y())
                            if horizontal_movement >= threshold and vertical_movement <= horizontal_movement * 1.5:
                                self.sc_send_control_press(obj)
                                owner = self.sc_sound_owner(obj)
                                if owner is not None and hasattr(owner, "last_slider_val"):
                                    owner.last_slider_val[id(obj)] = obj.value()
                                self.sc_slider_delegated = True
                                self.sc_drag_pressed = False
                                return False
                            if vertical_movement <= horizontal_movement * 1.5:
                                event.accept()
                                return True
                        if isinstance(obj, (_QtPushButton, _QtCheckBox)):
                            obj.setDown(False)
                        self.sc_dragging = True
                    self.sc_set_drag_values(
                        self.sc_drag_start_x - total_delta.x(),
                        self.sc_drag_raw_start_y - total_delta.y(),
                    )
                    self.sc_sample_drag_velocity(event)
                    event.accept()
                    return True
                elif event_type == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                    was_pressed = self.sc_drag_pressed
                    was_dragging = self.sc_dragging
                    self.sc_drag_pressed = False
                    self.sc_dragging = False
                    if not was_pressed:
                        return False
                    if was_dragging:
                        if isinstance(obj, (_QtPushButton, _QtCheckBox, _QtSlider, _QtComboBox)) or (
                            isinstance(self, QAbstractItemView) and obj is self.viewport()
                        ):
                            obj.releaseMouse()
                        self.sc_sample_drag_velocity(event)
                        velocity = self.sc_drag_velocity_y
                        outside = self.sc_drag_float_y < self.sc_drag_real_min_y or self.sc_drag_float_y > self.sc_drag_real_max_y
                        self.sc_current = self.sc_target = self.sc_drag_float_y
                        if outside or abs(velocity) >= self.DRAG_STOP_SPEED:
                            self.sc_coast_velocity_y = velocity
                            self.sc_last_time = time.perf_counter()
                            self.sc_timer.start()
                        event.accept()
                        return True
                    if isinstance(self, QAbstractItemView) and obj is self.viewport() and was_pressed:
                        obj.releaseMouse()
                        combo_owner_ref = getattr(self, "sc_combo_owner_ref", None)
                        combo_owner = combo_owner_ref() if combo_owner_ref is not None else None
                        if getattr(self, "sc_combo_popup", False) and combo_owner is not None:
                            model_index = self.indexAt(self.sc_control_press_position.toPoint())
                            if model_index.isValid() and model_index.flags() & Qt.ItemFlag.ItemIsEnabled:
                                row = model_index.row()
                                combo_owner.setCurrentIndex(row)
                                combo_owner.activated.emit(row)
                                combo_owner.textActivated.emit(combo_owner.itemText(row))
                                self.sc_play_confirmed_control_sound(combo_owner)
                                combo_owner.hidePopup()
                                event.accept()
                                return True
                        press_event = QMouseEvent(
                            QEvent.Type.MouseButtonPress,
                            self.sc_control_press_position,
                            self.sc_control_press_global_position,
                            Qt.MouseButton.LeftButton,
                            Qt.MouseButton.LeftButton,
                            self.sc_control_press_modifiers,
                        )
                        self.mousePressEvent(press_event)
                        self.mouseReleaseEvent(event)
                        self.sc_resume_spring()
                        event.accept()
                        return True
                    if isinstance(obj, (_QtPushButton, _QtCheckBox, _QtSlider, _QtComboBox)) and was_pressed:
                        previous_checked = obj.isChecked() if isinstance(obj, _QtCheckBox) else None
                        if isinstance(obj, (_QtPushButton, _QtCheckBox)):
                            obj.setDown(False)
                        obj.releaseMouse()
                        self.sc_send_control_press(obj)
                        if not isinstance(obj, (_QtCheckBox, _QtSlider)):
                            self.sc_play_confirmed_control_sound(obj)
                        obj.mouseReleaseEvent(event)
                        if isinstance(obj, _QtCheckBox):
                            self.sc_play_confirmed_control_sound(obj, previous_checked)
                        self.sc_resume_spring()
                        event.accept()
                        return True
                    if self.sc_drag_start_y < self.sc_drag_real_min_y or self.sc_drag_start_y > self.sc_drag_real_max_y:
                        self.sc_current = self.sc_drag_start_y
                        self.sc_target = max(self.sc_drag_real_min_y, min(self.sc_drag_real_max_y, self.sc_drag_start_y))
                        self.sc_last_time = time.perf_counter()
                        self.sc_timer.start()
                elif event_type in (QEvent.Type.Hide, QEvent.Type.Leave) and not (QApplication.mouseButtons() & Qt.MouseButton.LeftButton):
                    self.sc_drag_pressed = False
                    self.sc_dragging = False

            sb = getattr(self, "verticalScrollBar", lambda: None)()
            if sb and obj == sb:
                if event.type() == QEvent.Type.MouseButtonPress:
                    self.sc_timer.stop()
                    self.sc_stop_drag_momentum()
                    real_min = sb.minimum() + self.sc_added_overshoot_min
                    real_max = sb.maximum() - self.sc_added_overshoot_max
                    value = max(real_min, min(real_max, sb.value()))
                    self.sc_ignore_value_change = True
                    sb.setMinimum(real_min)
                    sb.setMaximum(real_max)
                    sb.setValue(value)
                    self.sc_ignore_value_change = False
                    self.sc_added_overshoot_min = 0
                    self.sc_added_overshoot_max = 0
                    self.sc_current = float(value)
                    self.sc_target = float(value)
                    self.sc_last_native_value = value
        except Exception:
            pass
            
        if hasattr(super(), "eventFilter"):
            return super().eventFilter(obj, event)
        return False

class SmoothListView(SmoothScrollMixin, QListView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAutoScroll(False)
        self.init_smooth_scroll()

    def showEvent(self, event):
        super().showEvent(event)
        self.sc_reset_to_native()

    def hideEvent(self, event):
        self.sc_reset_to_native()
        super().hideEvent(event)

    def paintEvent(self, event):
        if getattr(self, "sc_combo_popup", False):
            painter = QPainter(self.viewport())
            painter.fillRect(self.viewport().rect(), self.viewport().palette().color(QPalette.ColorRole.Base))
            painter.end()
        super().paintEvent(event)

    def scrollContentsBy(self, dx, dy):
        if dx or dy:
            self.sc_close_child_popups()
        super().scrollContentsBy(dx, dy)
        if getattr(self, "sc_combo_popup", False):
            self.viewport().repaint()

class SmoothTreeView(SmoothScrollMixin, QTreeView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAutoScroll(False)
        self.init_smooth_scroll()

    def showEvent(self, event):
        super().showEvent(event)
        self.sc_reset_to_native()

    def hideEvent(self, event):
        self.sc_reset_to_native()
        self.sc_drag_pressed = False
        self.sc_dragging = False
        self.viewport().releaseMouse()
        super().hideEvent(event)

    def paintEvent(self, event):
        self.executeDelayedItemsLayout()
        scrollbar = self.verticalScrollBar()
        value = scrollbar.value()
        if value >= 0:
            super().paintEvent(event)
            return
        painter = QPainter(self.viewport())
        painter.setClipRegion(event.region())
        with QSignalBlocker(scrollbar):
            scrollbar.setValue(0)
            try:
                painter.translate(0, -value)
                self.drawTree(painter, event.region().translated(0, value))
            finally:
                scrollbar.setValue(value)
        painter.end()

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        value = self.verticalScrollBar().value()
        if value < 0 or value + dy < 0:
            self.viewport().update()

class SmoothListWidget(SmoothScrollMixin, HoverListWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.init_smooth_scroll()
        self._hover_sync_pending = False

    def showEvent(self, event):
        super().showEvent(event)
        self.sc_reset_to_native()
        self.doItemsLayout()
        self.viewport().update()

    def hideEvent(self, event):
        self.sc_reset_to_native()
        self.sc_drag_pressed = False
        self.sc_dragging = False
        self.viewport().releaseMouse()
        super().hideEvent(event)

    def sync_hover_under_cursor(self):
        self._hover_sync_pending = False
        if not self.isVisible():
            return
        viewport = self.viewport()
        global_position = QCursor.pos()
        position = viewport.mapFromGlobal(global_position)
        if not viewport.rect().contains(position):
            return
        event = QMouseEvent(
            QEvent.Type.MouseMove,
            QPointF(position),
            QPointF(global_position),
            Qt.MouseButton.NoButton,
            Qt.MouseButton.NoButton,
            QApplication.keyboardModifiers(),
        )
        QApplication.sendEvent(viewport, event)

    def scrollContentsBy(self, dx, dy):
        if dx or dy:
            self.sc_close_child_popups()
        super().scrollContentsBy(dx, dy)
        if dx or dy:
            self.repaint_after_scroll()
            if self.property("syncHoverOnScroll") and not self._hover_sync_pending:
                self._hover_sync_pending = True
                QTimer.singleShot(0, self.sync_hover_under_cursor)

    def repaint_after_scroll(self):
        self.viewport().update()

class TimingPointDelegate(QStyledItemDelegate):
    timeEdited = pyqtSignal(int, int)

    def text_layout(self, index, rect):
        view = self.parent()
        text = index.data()
        label, separator, milliseconds = text.rpartition("  -  ")
        prefix = label + separator
        font = view.font()
        metrics = QFontMetrics(font)
        bounds = rect.adjusted(round(13 * widget_ui_scale(view)), 0, -6, 0)
        width = metrics.horizontalAdvance(text)
        if width > bounds.width():
            font.setPixelSize(max(7, int(QFontInfo(font).pixelSize() * bounds.width() / width)))
            metrics = QFontMetrics(font)
        height = metrics.height() + 6
        ms_rect = QRect(bounds.left() + metrics.horizontalAdvance(prefix), rect.y() + (rect.height() - height) // 2,
                        metrics.horizontalAdvance(milliseconds) + 4, height)
        return font, bounds, ms_rect, prefix

    def paint(self, painter, option, index):
        background = QStyleOptionViewItem(option)
        self.initStyleOption(background, index)
        background.text = ""
        view = self.parent()
        view.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, background, painter, view)
        font, bounds, _, prefix = self.text_layout(index, option.rect)
        editing = view.state() == QAbstractItemView.State.EditingState and view.currentIndex() == index
        painter.save()
        painter.setClipRect(bounds)
        painter.setFont(font)
        painter.setPen(index.data(Qt.ItemDataRole.ForegroundRole).color())
        painter.drawText(bounds, Qt.AlignmentFlag.AlignVCenter, prefix if editing else index.data())
        painter.restore()

    def createEditor(self, parent, option, index):
        return MillisecondEdit(parent)

    def setEditorData(self, editor, index):
        editor.setText(str(round_editor_milliseconds(index.data(Qt.ItemDataRole.UserRole)['time'])))
        editor.selectAll()

    def updateEditorGeometry(self, editor, option, index):
        font, bounds, rect, _ = self.text_layout(index, option.rect)
        editor.setFont(font)
        width = max(rect.width(), QFontMetrics(font).horizontalAdvance("0000000") + 8)
        rect.setWidth(min(bounds.right() - rect.left() + 1, width))
        editor.setGeometry(rect)

    def setModelData(self, editor, model, index):
        if editor.text():
            self.timeEdited.emit(index.row(), int(editor.text()))

class TimingPointList(SmoothListWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setItemDelegate(TimingPointDelegate(self))

    def milliseconds_at(self, pos):
        index = self.indexAt(pos)
        if index.isValid():
            _, _, rect, _ = self.itemDelegate().text_layout(index, self.visualRect(index))
            if rect.contains(pos):
                return self.item(index.row())
        return None

    def mouseMoveEvent(self, event):
        cursor = Qt.CursorShape.IBeamCursor if self.milliseconds_at(event.pos()) else Qt.CursorShape.ArrowCursor
        self.viewport().setCursor(cursor)
        super().mouseMoveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            item = self.milliseconds_at(event.pos())
            if item is not None:
                self.setCurrentItem(item)
                self.editItem(item)
                return
        super().mousePressEvent(event)

class BookmarkTextEdit(SmoothScrollMixin, QTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.sc_wheel_step = 36.0
        self.setAcceptRichText(False)
        self.init_smooth_scroll()

    def eventFilter(self, obj, event):
        pressed = getattr(self, 'sc_drag_pressed', False)
        dragging = getattr(self, 'sc_dragging', False)
        if obj is self.viewport() and event.type() == QEvent.Type.MouseMove and pressed and not dragging and event.buttons() & Qt.MouseButton.LeftButton:
            delta = event.globalPosition() - self.sc_drag_press_pos
            if max(abs(delta.x()), abs(delta.y())) < QApplication.startDragDistance():
                event.accept()
                return True
            if abs(delta.x()) >= abs(delta.y()):
                self.sc_drag_pressed = False
                self.sc_send_control_press(self)
                return False
        handled = super().eventFilter(obj, event)
        if obj is self.viewport():
            if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self.setFocus(Qt.FocusReason.MouseFocusReason)
                if self.sc_drag_pressed:
                    event.accept()
                    return True
            if event.type() == QEvent.Type.MouseMove and pressed:
                event.accept()
                return True
            if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton and pressed:
                if not dragging:
                    self.sc_send_control_press(self)
                    super().mouseReleaseEvent(event)
                event.accept()
                return True
        return handled

    def hideEvent(self, event):
        self.sc_reset_to_native()
        self.sc_drag_pressed = False
        self.sc_dragging = False
        super().hideEvent(event)


class SmoothScrollArea(SmoothScrollMixin, QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.init_smooth_scroll()

    def scrollContentsBy(self, dx, dy):
        if dx or dy:
            self.sc_close_child_popups()
        super().scrollContentsBy(dx, dy)

    def setWidget(self, widget):
        super().setWidget(widget)
        for child in widget.findChildren(QWidget):
            if isinstance(child, (_QtPushButton, _QtCheckBox, _QtSlider, _QtComboBox)):
                self.sc_install_drag_target(child)

class IgnoreWheelSlider(QSlider):
    def wheelEvent(self, e: QWheelEvent):
        e.ignore()

class ComboBoxItemDelegate(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.view_ref = weakref.ref(view)

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if option.font.pointSizeF() <= 0:
            font = QFont(option.font)
            pixel_size = font.pixelSize()
            view = self.view_ref()
            dpi = view.logicalDpiY() if view is not None else 96
            font.setPointSizeF(max(1.0, pixel_size * 72.0 / max(1, dpi)) if pixel_size > 0 else 10.0)
            option.font = font
        option.displayAlignment = Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        view = self.view_ref()
        size.setHeight(max(15, int(round(30 * widget_ui_scale(view)))))
        return size

    def hovered_index(self):
        view = self.view_ref()
        if view is None or not view.isVisible():
            return QModelIndex()
        viewport = view.viewport()
        position = viewport.mapFromGlobal(QCursor.pos())
        if not viewport.rect().contains(position):
            return QModelIndex()
        index = view.indexAt(position)
        if not index.isValid() or not index.flags() & Qt.ItemFlag.ItemIsEnabled:
            return QModelIndex()
        return index

    def paint(self, painter, option, index):
        view = self.view_ref()
        if view is not None:
            visible_rect = option.rect.intersected(view.viewport().rect())
            if visible_rect.height() < min(8, option.rect.height()):
                return
        hovered_index = self.hovered_index()
        if hovered_index.isValid():
            option.state &= ~(QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver)
            if index == hovered_index:
                option.state |= QStyle.StateFlag.State_Selected | QStyle.StateFlag.State_MouseOver
        super().paint(painter, option, index)

class ComboBoxPopup(QWidget):
    def __init__(self, combo):
        super().__init__(combo)
        self.combo_ref = weakref.ref(combo)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.backdrop = QFrame(self)
        self.backdrop.setObjectName("ComboBoxPopupPanel")
        self.backdrop.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.panel = QFrame(self)
        self.panel.setObjectName("ComboBoxPopupPanel")
        self.panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.panel_layout = QVBoxLayout(self.panel)
        self.panel_layout.setContentsMargins(2, 2, 2, 2)
        self.panel_layout.setSpacing(0)
        self.opacity_effect = QGraphicsOpacityEffect(self.panel)
        self.opacity_effect.setOpacity(1.0)
        self.panel.setGraphicsEffect(self.opacity_effect)
        self.opacity_effect.setEnabled(False)
        self.open_animation = QParallelAnimationGroup(self)
        self.open_geometry_animation = QPropertyAnimation(self, b"geometry", self.open_animation)
        self.open_opacity_animation = QPropertyAnimation(self.opacity_effect, b"opacity", self.open_animation)
        self.open_animation.addAnimation(self.open_geometry_animation)
        self.open_animation.addAnimation(self.open_opacity_animation)
        self.close_animation = QParallelAnimationGroup(self)
        self.close_geometry_animation = QPropertyAnimation(self, b"geometry", self.close_animation)
        self.close_opacity_animation = QPropertyAnimation(self.opacity_effect, b"opacity", self.close_animation)
        self.close_animation.addAnimation(self.close_geometry_animation)
        self.close_animation.addAnimation(self.close_opacity_animation)
        self.open_animation.finished.connect(self._finish_show)
        self.close_animation.finished.connect(self._finish_hide)
        self.closing = False
        self.popup_view = None
        self._event_filter_installed = False
        self.backdrop.hide()
        self.hide()

    def set_view(self, view):
        if self.popup_view is view:
            return
        if self.popup_view is not None:
            self.panel_layout.removeWidget(self.popup_view)
        self.popup_view = view
        view.setParent(self.panel)
        self.panel_layout.addWidget(view)

    def attach_to_host(self):
        combo = self.combo_ref()
        host = combo.window() if combo is not None else None
        if host is not None and (self.parentWidget() is not host or self.isWindow()):
            self.hide()
            self.setParent(host, Qt.WindowType.Widget)
        return host

    def show_animated(self, geometry):
        combo = self.combo_ref()
        host = self.attach_to_host()
        if host is not None:
            geometry = QRect(host.mapFromGlobal(geometry.topLeft()), geometry.size())
        scale = widget_ui_scale(combo) if combo is not None else 1.0
        margin = max(1, int(round(2 * scale)))
        self.panel_layout.setContentsMargins(margin, margin, margin, margin)
        was_visible = self.isVisible()
        was_closing = self.closing
        current_geometry = QRect(self.geometry())
        current_opacity = self.opacity_effect.opacity() if self.opacity_effect.isEnabled() else 1.0
        self.open_animation.stop()
        self.close_animation.stop()
        self.closing = False
        self.opacity_effect.setEnabled(True)
        if not was_closing:
            self.backdrop.hide()
        self.setGeometry(geometry)
        final_geometry = QRect(self.geometry())
        self.backdrop.setGeometry(self.rect())
        self.panel.setGeometry(self.rect())
        self.panel.ensurePolished()
        self.panel_layout.activate()
        if self.popup_view is not None:
            self.popup_view.ensurePolished()
            self.popup_view.updateGeometry()
            self.popup_view.doItemsLayout()
        self.update()
        self.opacity_effect.update()
        app = QApplication.instance()
        if app is not None and not self._event_filter_installed:
            app.installEventFilter(self)
            self._event_filter_installed = True
        if was_visible:
            start_geometry = current_geometry
            start_opacity = current_opacity
        else:
            start_geometry = QRect(final_geometry)
            start_geometry.translate(0, -max(4, int(round(10 * scale))))
            start_opacity = 0.0
        self.setGeometry(start_geometry)
        self.opacity_effect.setOpacity(start_opacity)
        self.show()
        self.raise_()
        self.panel_layout.activate()
        if self.popup_view is not None:
            self.popup_view.doItemsLayout()
            self.popup_view.viewport().update()
        self.open_geometry_animation.setDuration(125)
        self.open_geometry_animation.setStartValue(start_geometry)
        self.open_geometry_animation.setEndValue(final_geometry)
        self.open_geometry_animation.setEasingCurve(QEasingCurve.Type.Linear)
        self.open_opacity_animation.setDuration(125)
        self.open_opacity_animation.setStartValue(start_opacity)
        self.open_opacity_animation.setEndValue(1.0)
        self.open_opacity_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.open_animation.start()

    def hide_animated(self):
        if not self.isVisible() or self.closing:
            return
        self.open_animation.stop()
        self.close_animation.stop()
        self.closing = True
        self.backdrop.setGeometry(self.rect())
        self.backdrop.show()
        self.backdrop.lower()
        self.panel.raise_()
        self.opacity_effect.setEnabled(True)
        start_geometry = QRect(self.geometry())
        start_opacity = self.opacity_effect.opacity()
        end_geometry = QRect(start_geometry)
        combo = self.combo_ref()
        scale = widget_ui_scale(combo) if combo is not None else 1.0
        end_geometry.translate(0, -max(4, int(round(8 * scale))))
        self.close_geometry_animation.setDuration(100)
        self.close_geometry_animation.setStartValue(start_geometry)
        self.close_geometry_animation.setEndValue(end_geometry)
        self.close_geometry_animation.setEasingCurve(QEasingCurve.Type.Linear)
        self.close_opacity_animation.setDuration(100)
        self.close_opacity_animation.setStartValue(start_opacity)
        self.close_opacity_animation.setEndValue(0.0)
        self.close_opacity_animation.setEasingCurve(QEasingCurve.Type.InCubic)
        self.close_animation.start()

    def _finish_show(self):
        if self.isVisible() and not self.closing:
            self.opacity_effect.setOpacity(1.0)
            self.opacity_effect.setEnabled(False)
            self.backdrop.hide()
            self.panel.update()

    def _finish_hide(self):
        if self.closing:
            self.hide()

    def resizeEvent(self, event):
        self.backdrop.setGeometry(self.rect())
        self.panel.setGeometry(self.rect())
        super().resizeEvent(event)

    def eventFilter(self, obj, event):
        if self.isVisible() and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            combo = self.combo_ref()
            if combo is not None:
                combo.hidePopup()
                event.accept()
                return True
        if self.isVisible() and event.type() == QEvent.Type.MouseButtonPress:
            try:
                global_position = event.globalPosition().toPoint()
            except AttributeError:
                global_position = QCursor.pos()
            if not self.rect().contains(self.mapFromGlobal(global_position)):
                combo = self.combo_ref()
                if combo is not None:
                    if combo.rect().contains(combo.mapFromGlobal(global_position)):
                        return False
                    combo.hidePopup()
                    return False
        return super().eventFilter(obj, event)

    def hideEvent(self, event):
        self.open_animation.stop()
        self.close_animation.stop()
        self.closing = False
        self.opacity_effect.setOpacity(1.0)
        self.opacity_effect.setEnabled(False)
        self.backdrop.hide()
        app = QApplication.instance()
        if app is not None and self._event_filter_installed:
            app.removeEventFilter(self)
            self._event_filter_installed = False
        combo = self.combo_ref()
        if combo is not None:
            combo._popup_hidden()
        super().hideEvent(event)

class IgnoreWheelComboBox(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        app = QApplication.instance()
        self._combo_base_style = getattr(app, "_combo_base_style", None)
        if self._combo_base_style is None:
            self._combo_base_style = QStyleFactory.create("Fusion")
            if self._combo_base_style is not None:
                self._combo_base_style.setParent(app)
                app._combo_base_style = self._combo_base_style
        if self._combo_base_style is not None:
            self.setStyle(self._combo_base_style)
        self._popup = None
        self._combo_item_delegate = None
        self.setView(SmoothListView(self))
        self._popup = ComboBoxPopup(self)
        if self._combo_base_style is not None:
            self._popup.setStyle(self._combo_base_style)
            self._popup.panel.setStyle(self._combo_base_style)
        self._popup.set_view(self.view())
        self.setMaxVisibleItems(12)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._hover_progress = 0.0
        self._hover_target = 0.0
        self._click_flash = 0.0
        self._combo_last_frame = time.perf_counter()
        self.currentIndexChanged.connect(self._flash_selection)

    def setView(self, view):
        super().setView(view)
        combo_style = getattr(self, "_combo_base_style", None)
        if combo_style is not None:
            view.setStyle(combo_style)
        view.setAutoScroll(False)
        view.setMouseTracking(True)
        view.viewport().setMouseTracking(True)
        view.setTextElideMode(Qt.TextElideMode.ElideNone)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        view.setUniformItemSizes(True)
        scroll_bar = view.verticalScrollBar()
        scroll_bar.setProperty("dropdownScrollBar", True)
        scroll_bar.setFixedWidth(max(6, int(round(12 * widget_ui_scale(self)))))
        scroll_bar.update()
        delegate = ComboBoxItemDelegate(view)
        super().setItemDelegate(delegate)
        self._combo_item_delegate = delegate
        view.clicked.connect(self._activate_popup_index)
        view.installEventFilter(self)
        if self._popup is not None:
            self._popup.set_view(view)

    def _popup_style(self):
        brightness = widget_ui_brightness(self)
        item_value = max(0, brightness - 9)
        depth_value = max(0, brightness - int(20 + brightness / 10))
        text_color = "#171717" if brightness > 180 else UI_THEME["text_primary"]
        item_color = f"#{item_value:02x}{item_value:02x}{item_value:02x}"
        depth_color = f"#{depth_value:02x}{depth_value:02x}{depth_value:02x}"
        return scale_stylesheet_dimensions(f"""
QFrame#ComboBoxPopupPanel {{
    background-color: {item_color};
    border: 2px solid {depth_color};
    border-radius: 10px;
}}
QListView {{
    background-color: transparent;
    color: {text_color};
    border: none;
    outline: none;
    padding: 6px;
    font-size: 10pt;
}}
QListView::item {{
    background-color: {item_color};
    border-radius: 5px;
    min-height: 24px;
    margin: 1px 0px;
    padding: 2px 6px;
}}
QListView::item:hover, QListView::item:selected {{
    background-color: {ACCENT_COLOR};
    color: white;
}}
QScrollBar:vertical {{
    background-color: transparent;
    border: none;
    width: 12px;
    margin: 0px;
}}
QScrollBar::handle:vertical {{
    background-color: {ACCENT_COLOR};
    min-height: 24px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical:hover {{
    background-color: {ACCENT_HOVER};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background-color: transparent;
}}
""", widget_ui_scale(self))

    def _prepare_popup_view(self):
        view = self.view()
        view.setModel(self.model())
        view.setRootIndex(self.rootModelIndex())
        view.setModelColumn(self.modelColumn())
        font = QFont(self.font())
        if font.pointSizeF() <= 0:
            pixel_size = font.pixelSize()
            if pixel_size > 0:
                font.setPointSizeF(max(1.0, pixel_size * 72.0 / max(1, self.logicalDpiY())))
        view.setFont(font)
        view.verticalScrollBar().setFixedWidth(max(6, int(round(12 * widget_ui_scale(self)))))
        view.sc_combo_popup = True
        view.sc_combo_owner_ref = weakref.ref(self)
        view.setAutoScroll(False)
        viewport = view.viewport()
        brightness = widget_ui_brightness(self)
        item_value = max(0, brightness - 9)
        viewport_palette = viewport.palette()
        viewport_palette.setColor(QPalette.ColorRole.Base, QColor(item_value, item_value, item_value))
        viewport_palette.setColor(QPalette.ColorRole.Window, QColor(item_value, item_value, item_value))
        viewport.setPalette(viewport_palette)
        viewport.setAutoFillBackground(True)
        viewport.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        viewport.removeEventFilter(view)
        viewport.installEventFilter(view)
        if hasattr(view, "sc_reset_to_native"):
            view.sc_reset_to_native()
        model_index = self.model().index(self.currentIndex(), self.modelColumn(), self.rootModelIndex())
        if model_index.isValid() and view.model() is self.model():
            selection_model = view.selectionModel()
            if selection_model is not None and selection_model.model() is view.model():
                view.setCurrentIndex(model_index)
                selection_model.setCurrentIndex(
                    model_index,
                    QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows,
                )
                view.scrollTo(model_index, QAbstractItemView.ScrollHint.EnsureVisible)
                if hasattr(view, "sc_reset_to_native"):
                    view.sc_reset_to_native()
        return view

    def _popup_geometry(self, view):
        scale = widget_ui_scale(self)
        view.ensurePolished()
        view.doItemsLayout()
        row_heights = [max(15, int(round(30 * scale)))] * self.count()
        visible_rows = min(self.count(), self.maxVisibleItems())
        popup_padding = max(10, int(round(20 * scale)))
        content_height = sum(row_heights[:visible_rows]) + popup_padding
        anchor_gap = max(2, int(round(4 * scale)))
        anchor = self.mapToGlobal(QPoint(0, self.height() + anchor_gap))
        host = self.window()
        available = QRect(host.mapToGlobal(QPoint(0, 0)), host.size()) if host is not None else QRect(anchor.x(), anchor.y(), 560, 420)
        minimum_height = max(20, int(round(40 * scale)))
        screen_margin = max(8, int(round(16 * scale)))
        max_popup_height = max(minimum_height, min(max(minimum_height, int(round(420 * scale))), available.height() - screen_margin))
        popup_height = max(minimum_height, min(content_height, max_popup_height))
        needs_scrollbar = self.count() > visible_rows or sum(row_heights[:visible_rows]) + popup_padding > popup_height
        view.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOn if needs_scrollbar else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        font_metrics = QFontMetrics(view.font())
        text_width = max(
            (font_metrics.horizontalAdvance(self.itemText(row)) for row in range(self.count())),
            default=0,
        )
        content_width = text_width + max(14, int(round(28 * scale))) + (max(6, int(round(12 * scale))) if needs_scrollbar else 0)
        popup_width = max(1, self.width(), min(content_width, available.width()))
        x = min(max(anchor.x(), available.left()), max(available.left(), available.right() - popup_width + 1))
        y = anchor.y()
        if y + popup_height > available.bottom() + 1:
            y = self.mapToGlobal(QPoint(0, -popup_height - anchor_gap)).y()
        y = min(max(y, available.top()), max(available.top(), available.bottom() - popup_height + 1))
        return QRect(x, y, popup_width, popup_height)

    def _activate_popup_index(self, index):
        if not index.isValid() or not index.flags() & Qt.ItemFlag.ItemIsEnabled:
            return
        row = index.row()
        self.setCurrentIndex(row)
        self.activated.emit(row)
        self.textActivated.emit(self.itemText(row))
        self.hidePopup()

    def _popup_hidden(self):
        try:
            view = self.view()
            if view is None or view.model() is None:
                return
        except RuntimeError:
            return
        if hasattr(view, "sc_reset_to_native"):
            view.sc_reset_to_native()
        view.clearFocus()
        view.viewport().update()

    def eventFilter(self, obj, event):
        if obj is self.view() and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self.hidePopup()
                event.accept()
                return True
        return super().eventFilter(obj, event)

    def _flash_selection(self, index):
        if not self.isVisible() or not self.isEnabled():
            return
        self._click_flash = 1.0
        self._combo_last_frame = time.perf_counter()
        activate_ui_animation(self)

    def advance_ui_animation(self, now):
        if not self.isEnabled():
            self._hover_progress = 0.0
            self._hover_target = 0.0
            self._click_flash = 0.0
            self.update()
            return False
        dt = min(0.05, max(0.0, now - self._combo_last_frame))
        self._combo_last_frame = now
        self._click_flash = max(0.0, self._click_flash - dt / 0.16)
        hover_step = dt / 0.12
        if self._hover_progress < self._hover_target:
            self._hover_progress = min(self._hover_target, self._hover_progress + hover_step)
        elif self._hover_progress > self._hover_target:
            self._hover_progress = max(self._hover_target, self._hover_progress - hover_step)
        self.update()
        return self._click_flash > 0.001 or abs(self._hover_progress - self._hover_target) > 0.001

    def enterEvent(self, event):
        if self.isEnabled():
            self._hover_target = 1.0
            self._combo_last_frame = time.perf_counter()
            activate_ui_animation(self)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover_target = 0.0
        self._combo_last_frame = time.perf_counter()
        activate_ui_animation(self)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if self.isEnabled() and event.button() == Qt.MouseButton.LeftButton:
            self._click_flash = 1.0
            self._combo_last_frame = time.perf_counter()
            activate_ui_animation(self)
            if self._popup is not None and self._popup.isVisible() and not self._popup.closing:
                self.hidePopup()
            else:
                self.showPopup()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        if not self.isEnabled():
            self._hover_progress = 0.0
            self._hover_target = 0.0
            self._click_flash = 0.0
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        option.state &= ~QStyle.StateFlag.State_MouseOver
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.style().drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option, painter, self)
        overlay_strength = (
            min(1.0, self._hover_progress * 0.16 + self._click_flash * 0.42)
            if self.isEnabled()
            else 0.0
        )
        if overlay_strength > 0.001:
            overlay = QColor(255, 255, 255)
            overlay.setAlpha(int(round(255 * overlay_strength)))
            surface = _combo_surface_rect(self, option)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(overlay)
            radius = _control_overlay_radius(self, surface)
            painter.drawRoundedRect(surface, radius, radius)

        label_option = QStyleOptionComboBox(option)
        current_text = label_option.currentText
        label_option.currentText = ""
        self.style().drawControl(QStyle.ControlElement.CE_ComboBoxLabel, label_option, painter, self)
        text_rect = self.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox,
            option,
            QStyle.SubControl.SC_ComboBoxEditField,
            self,
        )
        foreground = self.currentData(Qt.ItemDataRole.ForegroundRole)
        if isinstance(foreground, QBrush):
            text_color = foreground.color()
        elif isinstance(foreground, QColor):
            text_color = foreground
        else:
            color_group = QPalette.ColorGroup.Active if self.isEnabled() else QPalette.ColorGroup.Disabled
            text_color = option.palette.color(color_group, QPalette.ColorRole.ButtonText)
        painter.setPen(text_color)
        painter.setFont(option.fontMetrics.font() if hasattr(option.fontMetrics, "font") else self.font())
        painter.setClipRect(text_rect)
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine,
            current_text,
        )
        painter.end()
    
    def wheelEvent(self, e: QWheelEvent):
        e.ignore()

    def hideEvent(self, event):
        ACTIVE_UI_ANIMATIONS.discard(self)
        self._hover_progress = 0.0
        self._hover_target = 0.0
        self._click_flash = 0.0
        try:
            view = self.view()
            owner_ref = getattr(view, "sc_combo_owner_ref", None)
            if owner_ref is not None and owner_ref() is self:
                view.sc_combo_owner_ref = None
        except RuntimeError:
            pass
        if self._popup is not None:
            self._popup.hide()
        super().hideEvent(event)

    def showPopup(self):
        if not self.isEnabled() or self.count() <= 0:
            return
        if self._popup.isVisible() and not self._popup.closing:
            self.hidePopup()
            return
        self._popup.attach_to_host()
        popup_style = self._popup_style()
        self._popup.panel.setStyleSheet(popup_style)
        self._popup.backdrop.setStyleSheet(popup_style)
        for surface in (self._popup.panel, self._popup.backdrop):
            surface.style().unpolish(surface)
            surface.style().polish(surface)
            surface.update()
        view = self._prepare_popup_view()
        focus_policy = Qt.FocusPolicy.NoFocus if self.focusPolicy() == Qt.FocusPolicy.NoFocus else Qt.FocusPolicy.StrongFocus
        view.setFocusPolicy(focus_policy)
        self._popup.show_animated(self._popup_geometry(view))
        if focus_policy != Qt.FocusPolicy.NoFocus:
            view.setFocus(Qt.FocusReason.PopupFocusReason)
        view.viewport().update()
        
    def hidePopup(self):
        self._popup.hide_animated()

class AllCustomNotesComboBox(IgnoreWheelComboBox):
    def initStyleOption(self, option):
        super().initStyleOption(option)
        index = self.currentIndex()
        option.currentText = f"All ({self.itemText(index)})" if index >= 0 else "All"

class NoMenuLineEdit(QLineEdit):
    def contextMenuEvent(self, e):
        pass

QComboBox = IgnoreWheelComboBox
