from .ui_utils import *
import shutil
import threading
import uuid
from pathlib import Path
from PIL import ExifTags, Image, ImageOps
from .video import (
    VideoJobWorker,
    commit_video_result,
    find_project_video,
    find_video_backup,
    format_file_size,
    format_video_duration,
    load_video_settings,
    save_video_settings,
)
from PyQt6.QtCore import QRunnable, QThreadPool
from PyQt6.QtGui import QCursor, QFont, QFontMetricsF, QIntValidator
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QGraphicsColorizeEffect, QSpacerItem, QSizePolicy

register_shared_globals(globals())

PROJECT_DELETE_SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="1em" height="1em" viewBox="0 0 24 24"><path fill="#FFFFFF" d="M7.035 3.5c-.9 0-1.629.675-1.737 1.527A.8.8 0 0 1 5.5 5h13q.105 0 .201.027A1.75 1.75 0 0 0 16.965 3.5zM6.85 19.83a.75.75 0 0 0 .745.67h8.807a.75.75 0 0 0 .746-.67L18.59 6.496a1 1 0 0 1-.09.005h-13a1 1 0 0 1-.091-.005zM3.803 5.6A3.25 3.25 0 0 1 7.035 2h9.93a3.25 3.25 0 0 1 3.231 3.6L18.64 19.991A2.25 2.25 0 0 1 16.403 22H7.596a2.25 2.25 0 0 1-2.237-2.008zm7.989 4.81a.25.25 0 0 1 .415 0l.67 1a.75.75 0 0 0 1.246-.835l-.669-1a1.75 1.75 0 0 0-2.909 0l-.669 1a.75.75 0 1 0 1.247.834zM9.636 12.6a.75.75 0 0 1 .257 1.028l-.364.607a.5.5 0 0 0 .428.757h.793a.75.75 0 0 1 0 1.5h-.793c-1.554 0-2.514-1.696-1.715-3.029l.365-.607a.75.75 0 0 1 1.029-.257m4.473 1.028a.75.75 0 1 1 1.286-.771l.364.607c.799 1.333-.161 3.028-1.715 3.028h-.794a.75.75 0 0 1 0-1.5h.794a.5.5 0 0 0 .429-.757z"/></svg>'
PROJECT_DELETE_RENDERER = None

class ProjectCoverLoadSignals(QObject):
    loaded = pyqtSignal(object, object)

class ProjectCoverLoadTask(QRunnable):
    def __init__(self, key, cover_path, pixel_size, signals, cancel_event):
        super().__init__()
        self.key = key
        self.cover_path = str(cover_path)
        self.pixel_size = pixel_size
        self.signals = signals
        self.cancel_event = cancel_event

    def run(self):
        if self.cancel_event.is_set():
            return
        try:
            with Image.open(self.cover_path) as source:
                scale = min(1.0, self.pixel_size / min(source.size))
                size = tuple(max(1, round(dimension * scale)) for dimension in source.size)
                source.draft("RGB", size)
                if source.getexif().get(ExifTags.Base.Orientation) in (5, 6, 7, 8):
                    size = size[::-1]
                cover = ImageOps.exif_transpose(source).convert("RGBA")
                if cover.size != size:
                    cover = cover.resize(size, Image.Resampling.BILINEAR)
                image = QImage(
                    cover.tobytes(), cover.width, cover.height, cover.width * 4,
                    QImage.Format.Format_RGBA8888,
                ).copy()
        except Exception:
            image = QImage()
        if self.cancel_event.is_set():
            return
        try:
            self.signals.loaded.emit(self.key, image)
        except BaseException:
            pass

class ProjectListLoadSignals(QObject):
    loaded = pyqtSignal(int, object, object)

class ProjectListLoadTask(QRunnable):
    def __init__(self, generation, paths, resolver, cache, signals, cancel_event):
        super().__init__()
        self.generation = generation
        self.paths = paths
        self.resolver = resolver
        self.cache = cache
        self.signals = signals
        self.cancel_event = cancel_event

    def run(self):
        projects = []
        resolved_paths = []
        resolved_keys = set()
        for original_path in self.paths:
            if self.cancel_event.is_set():
                return
            try:
                path = Path(original_path)
                if self.resolver is not None:
                    path = self.resolver(path)
                key = StartScreen.normalized_project_path(path)
                if key in resolved_keys:
                    continue
                resolved_keys.add(key)
                resolved_paths.append(str(path))
                if not path.is_dir():
                    continue
                mtime = path.stat().st_mtime
                map_files = []
                signature_parts = []
                for file in path.iterdir():
                    if self.cancel_event.is_set():
                        return
                    if file.suffix.lower() in {".osu", ".txt"}:
                        stat = file.stat()
                        map_files.append(file)
                        signature_parts.append((file.name, stat.st_mtime_ns, stat.st_size))
                map_files.sort(key=lambda file: (file.name.casefold(), file.name))
                signature = tuple(sorted(signature_parts))
                cache_key = os.path.normcase(os.path.abspath(str(path)))
                cached = self.cache.get(cache_key)
                projects.append({
                    "path": str(path),
                    "name": path.name,
                    "mtime": mtime,
                    "notes": cached[1] if cached and cached[0] == signature else None,
                    "recent_index": len(resolved_paths) - 1,
                    "cover_path": StartScreen.find_project_cover(path),
                    "map_files": tuple(map_files),
                    "cache_key": cache_key,
                    "stats_signature": signature,
                })
            except OSError:
                if str(original_path) not in resolved_paths:
                    resolved_paths.append(str(original_path))
                continue
        if not self.cancel_event.is_set():
            try:
                self.signals.loaded.emit(self.generation, projects, resolved_paths)
            except RuntimeError:
                pass

class ProjectStatsLoadSignals(QObject):
    loaded = pyqtSignal(int, object)

class ProjectStatsLoadTask(QRunnable):
    def __init__(self, generation, projects, signals, cancel_event):
        super().__init__()
        self.generation = generation
        self.projects = projects
        self.signals = signals
        self.cancel_event = cancel_event

    def run(self):
        results = []
        for cache_key, signature, map_files in self.projects:
            if self.cancel_event.is_set():
                return
            results.append((
                cache_key,
                signature,
                StartScreen.count_project_objects(map_files, self.cancel_event),
            ))
        if self.cancel_event.is_set():
            return
        try:
            self.signals.loaded.emit(self.generation, results)
        except BaseException:
            pass

def initialize_project_delete(widget, callback):
    widget.delete_callback = callback
    widget.delete_hold_active = False
    widget.delete_hold_started = 0.0
    widget.delete_hold_progress = 0.0
    widget.delete_hold_triggered = False
    widget.delete_hold_last_frame = time.perf_counter()

def start_project_delete_hold(widget):
    if widget.delete_hold_triggered:
        return
    widget.delete_hold_active = True
    widget.delete_hold_started = time.perf_counter()
    widget.delete_hold_last_frame = widget.delete_hold_started
    widget.delete_hold_progress = 0.0
    activate_ui_animation(widget)
    widget.update()

def cancel_project_delete_hold(widget):
    widget.delete_hold_active = False
    if widget.delete_hold_progress > 0.0:
        activate_ui_animation(widget)
    widget.update()

def advance_project_delete_hold(widget, now):
    active = False
    dt = min(0.05, max(0.0, now - widget.delete_hold_last_frame))
    widget.delete_hold_last_frame = now
    if widget.delete_hold_active and not widget.delete_hold_triggered:
        widget.delete_hold_progress = min(1.0, (now - widget.delete_hold_started) / 0.85)
        active = widget.delete_hold_progress < 1.0
        if widget.delete_hold_progress >= 1.0:
            widget.delete_hold_active = False
            widget.delete_hold_triggered = True
            callback = widget.delete_callback
            if callback:
                QTimer.singleShot(0, callback)
    elif widget.delete_hold_progress > 0.0 and not widget.delete_hold_triggered:
        widget.delete_hold_progress = max(0.0, widget.delete_hold_progress - dt / 0.18)
        active = widget.delete_hold_progress > 0.0
    widget.update()
    return active

def reset_project_delete_hold(widget):
    widget.delete_hold_active = False
    widget.delete_hold_progress = 0.0
    widget.delete_hold_triggered = False
    widget.update()

def draw_project_delete_icon(painter, rect, progress, scale=None):
    global PROJECT_DELETE_RENDERER
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    background = QColor(10, 10, 10, 92)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(background)
    radius = min(7.0, rect.width() * 0.2, rect.height() * 0.2)
    painter.drawRoundedRect(rect, radius, radius)
    if progress > 0.0:
        painter.save()
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        painter.setClipPath(clip)
        fill_height = rect.height() * progress
        fill_color = QColor(ACCENT_COLOR)
        fill_color.setAlpha(235)
        painter.fillRect(QRectF(rect.left(), rect.bottom() - fill_height, rect.width(), fill_height), fill_color)
        painter.restore()
    if PROJECT_DELETE_RENDERER is None:
        PROJECT_DELETE_RENDERER = QSvgRenderer(QByteArray(PROJECT_DELETE_SVG))
    icon_padding = max(6.0 * (widget_ui_scale(painter.device()) if scale is None else scale), rect.width() * 0.19)
    PROJECT_DELETE_RENDERER.render(painter, rect.adjusted(icon_padding, icon_padding, -icon_padding, -icon_padding))
    painter.restore()

class ProjectCoverTile(QWidget):
    def __init__(self, name, cover_path, object_count=None, parent=None):
        super().__init__(parent)
        self.name = name
        self.cover_path = Path(cover_path)
        self.object_count = object_count
        self.cover_pixmap = None
        self.cover_request_key = None
        self.hovered = False
        self.cover_reveal_progress = 0.0
        self.animate_reveal_transform = True
        self.cover_reveal_direction = -1.0 if sum(ord(char) for char in name) % 2 else 1.0
        self.sort_rotation = 0.0
        self.hover_progress = 0.0
        self.hover_target = 0.0
        self.hover_last_frame = time.perf_counter()
        self.open_progress = 0.0
        self.open_started = 0.0
        self.open_callback = None
        self.title_scroll_offset = 0.0
        self.title_scroll_started = time.perf_counter()
        self.title_scroll_geometry = 0
        self.title_scroll_overflow = 0.0
        self.card_cache = None
        self.card_cache_key = None
        self.resting_card = None
        self.resting_card_key = None
        self.paint_layout_cache = None
        initialize_project_delete(self, None)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_cover_pixmap(self, pixmap):
        self.cover_pixmap = pixmap
        self.cover_reveal_progress = 0.0
        self.title_scroll_offset = 0.0
        self.title_scroll_started = time.perf_counter()
        self.card_cache = None
        self.card_cache_key = None
        self.update()

    def set_cover_reveal_progress(self, progress):
        self.cover_reveal_progress = max(0.0, min(1.0, float(progress)))
        self.update()

    def set_sort_rotation(self, rotation):
        rotation = float(rotation)
        if abs(rotation - self.sort_rotation) >= 0.01:
            self.sort_rotation = rotation
            self.update()

    def release_cover(self):
        self.cover_request_key = None
        if self.cover_pixmap is not None:
            self.cover_pixmap = None
            self.cover_reveal_progress = 0.0
            self.card_cache = None
            self.card_cache_key = None
            self.resting_card = None
            self.update()

    def set_hovered(self, hovered, animate=True):
        hovered = bool(hovered)
        if self.hovered != hovered:
            self.hovered = hovered
            self.hover_target = 1.0 if hovered else 0.0
            if animate:
                self.hover_last_frame = time.perf_counter()
                activate_ui_animation(self)
            else:
                self.hover_progress = self.hover_target
            self.update()

    def start_open_animation(self, callback):
        if self.open_callback is not None:
            return
        self.open_progress = 0.0
        self.open_started = time.perf_counter()
        self.open_callback = callback
        activate_ui_animation(self)

    def card_target_rect(self):
        return QRectF(self.get_paint_layout()[0])

    def get_paint_layout(self):
        cache_key = (self.width(), self.height())
        if self.paint_layout_cache is not None and self.paint_layout_cache[0] == cache_key:
            return self.paint_layout_cache[1]
        scale = widget_ui_scale(self)
        widget_rect = QRectF(self.rect())
        available_side = min(widget_rect.width(), widget_rect.height())
        open_scale = 1.075
        needed_padding = (available_side - max(1.0, available_side - 4.0 * scale) / open_scale) / 2.0
        padding = max(8.0 * scale, needed_padding) + 4.0 * scale
        side = max(1.0, available_side - padding * 2.0)
        target = QRectF(
            widget_rect.center().x() - side / 2.0,
            widget_rect.center().y() - side / 2.0,
            side,
            side,
        )
        font = self.font()
        font.setPointSize(max(1, int(round(12 * scale))))
        font.setBold(True)
        metrics = QFontMetricsF(font)
        text_rect = QRectF(
            target.left() + 12 * scale,
            target.bottom() - 48 * scale,
            target.width() - 24 * scale,
            38 * scale,
        )
        text_bounds = metrics.boundingRect(self.name)
        left_bearing = min(0.0, text_bounds.left())
        title_width = max(metrics.horizontalAdvance(self.name), text_bounds.right()) - left_bearing
        baseline = text_rect.center().y() + (metrics.ascent() - metrics.descent()) / 2.0
        text_origin = QPointF(text_rect.left() - left_bearing, baseline)
        icon_size = max(22.0 * scale, min(38.0 * scale, target.width() * 0.17))
        icon_inset = 9.0 * scale
        delete_rect = QRectF(
            target.right() - icon_size - icon_inset,
            target.top() + icon_inset,
            icon_size,
            icon_size,
        )
        layout = (target, scale, font, text_rect, title_width, text_origin, delete_rect)
        self.paint_layout_cache = (cache_key, layout)
        return layout

    def changeEvent(self, event):
        if event.type() in (
            QEvent.Type.FontChange,
            QEvent.Type.ApplicationFontChange,
            QEvent.Type.StyleChange,
        ):
            self.paint_layout_cache = None
            self.title_scroll_geometry = 0
            self.card_cache = None
            self.card_cache_key = None
        super().changeEvent(event)

    def delete_icon_rect(self):
        return QRectF(self.get_paint_layout()[6])

    def advance_ui_animation(self, now):
        active = False
        dt = min(0.05, max(0.0, now - self.hover_last_frame))
        self.hover_last_frame = now
        hover_distance = self.hover_target - self.hover_progress
        if abs(hover_distance) > 0.001:
            self.hover_progress += math.copysign(min(abs(hover_distance), dt / 0.12), hover_distance)
            active = True
        else:
            self.hover_progress = self.hover_target
        if self.open_callback is not None:
            linear = min(1.0, max(0.0, (now - self.open_started) / 0.16))
            self.open_progress = 1.0 - math.pow(1.0 - linear, 3.0)
            if linear >= 1.0:
                callback = self.open_callback
                self.open_callback = None
                self.update()
                QTimer.singleShot(16, callback)
            else:
                active = True
        if advance_project_delete_hold(self, now):
            active = True
        self.update()
        return active

    def update_title_scroll(self, now):
        if self.cover_pixmap is None or self.cover_reveal_progress < 1.0:
            return
        target, scale, _, text_rect, title_width, _, _ = self.get_paint_layout()
        available = max(1.0, target.width() - 24.0 * scale)
        geometry = max(1, int(round(available)))
        if geometry != self.title_scroll_geometry:
            self.title_scroll_overflow = max(0.0, title_width - available)
            self.title_scroll_geometry = geometry
        overflow = self.title_scroll_overflow
        if overflow <= 0.0:
            if self.title_scroll_offset != 0.0:
                self.title_scroll_offset = 0.0
                self.update()
            return
        pause = 0.9
        travel = overflow / 42.0
        cycle = pause * 2.0 + travel * 2.0
        position = (now - self.title_scroll_started) % cycle
        if position < pause:
            offset = 0.0
        elif position < pause + travel:
            offset = (position - pause) / travel * overflow
        elif position < pause * 2.0 + travel:
            offset = overflow
        else:
            offset = (1.0 - (position - pause * 2.0 - travel) / travel) * overflow
        if abs(offset - self.title_scroll_offset) >= 0.05:
            self.title_scroll_offset = offset
            if self.sort_rotation == 0.0 and self.open_progress == 0.0:
                center = target.center()
                title_scale = 0.985 + 0.015 * self.hover_progress
                top_left = center + (text_rect.topLeft() - center) * title_scale
                title_rect = QRectF(top_left, text_rect.size() * title_scale)
                self.update(title_rect.adjusted(-1, -1, 1, 1).toAlignedRect())
            else:
                self.update()

    def get_card_cache(self, side, scale=None):
        scale = widget_ui_scale(self) if scale is None else scale
        dpr = max(1.0, float(self.devicePixelRatioF()))
        pixel_side = max(1, int(round(side * dpr)))
        pixmap_key = self.cover_pixmap.cacheKey() if self.cover_pixmap and not self.cover_pixmap.isNull() else 0
        cache_key = (pixel_side, round(dpr, 4), pixmap_key, self.object_count, round(scale, 3))
        if self.card_cache is not None and self.card_cache_key == cache_key:
            return self.card_cache
        card = QPixmap(pixel_side, pixel_side)
        card.setDevicePixelRatio(dpr)
        card.fill(Qt.GlobalColor.transparent)
        card_painter = QPainter(card)
        card_painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        card_painter.setFont(self.font())
        target = QRectF(0.0, 0.0, side, side)
        clip = QPainterPath()
        radius = max(2.0, 8.0 * scale)
        clip.addRoundedRect(target, radius, radius)
        card_painter.setClipPath(clip)
        card_painter.fillRect(target, QColor(15, 15, 15))
        if self.cover_pixmap and not self.cover_pixmap.isNull():
            source_width = max(1.0, float(self.cover_pixmap.width()))
            source_height = max(1.0, float(self.cover_pixmap.height()))
            source_ratio = source_width / source_height
            if abs(source_ratio - 1.0) / max(source_ratio, 1.0) <= 0.025:
                source = QRectF(0.0, 0.0, source_width, source_height)
            elif source_ratio > 1.0:
                source = QRectF((source_width - source_height) / 2.0, 0.0, source_height, source_height)
            else:
                source = QRectF(0.0, (source_height - source_width) / 2.0, source_width, source_width)
            card_painter.drawPixmap(target, self.cover_pixmap, source)
        if self.object_count is not None:
            count_height = max(36.0 * scale, side * 0.2)
            count_gradient = QLinearGradient(0.0, 0.0, 0.0, count_height)
            count_gradient.setColorAt(0.0, QColor(0, 0, 0, 215))
            count_gradient.setColorAt(1.0, QColor(0, 0, 0, 0))
            card_painter.fillRect(QRectF(0.0, 0.0, side, count_height), count_gradient)
            count_font = card_painter.font()
            count_font.setPointSize(max(1, int(round(10 * scale))))
            count_font.setBold(True)
            card_painter.setFont(count_font)
            card_painter.setPen(QColor("white"))
            card_painter.drawText(
                QRectF(12.0 * scale, 7.0 * scale, side - 24.0 * scale, 24.0 * scale),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                f"{self.object_count:,} objects",
            )
        overlay_height = max(52.0 * scale, side * 0.28)
        gradient = QLinearGradient(0.0, side - overlay_height, 0.0, side)
        gradient.setColorAt(0.0, QColor(0, 0, 0, 0))
        gradient.setColorAt(0.35, QColor(0, 0, 0, 125))
        gradient.setColorAt(1.0, QColor(0, 0, 0, 225))
        card_painter.fillRect(QRectF(0.0, side - overlay_height, side, overlay_height), gradient)
        target_rect, _, font, text_rect, title_width, text_origin, delete_rect = self.get_paint_layout()
        offset = target_rect.topLeft()
        if title_width <= text_rect.width():
            card_painter.setPen(QColor("white"))
            card_painter.setFont(font)
            card_painter.drawText(text_origin - offset, self.name)
        draw_project_delete_icon(card_painter, delete_rect.translated(-offset), 0.0, scale)
        card_painter.end()
        self.card_cache = card
        self.card_cache_key = cache_key
        return card

    def paintEvent(self, event):
        painter = QPainter(self)
        self.paint_cover(painter)
        painter.end()

    def paint_cover(self, painter, origin=None):
        reveal = self.cover_reveal_progress
        if reveal <= 0.0:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if origin is not None:
            painter.translate(origin)
        target, scale, font, text_rect, title_width, text_origin, delete_rect = self.get_paint_layout()
        side = target.width()
        reveal_scale = 0.985 + 0.015 * self.hover_progress + 0.075 * self.open_progress
        reveal_rotation = self.sort_rotation
        if self.animate_reveal_transform:
            reveal_scale *= 0.9 + 0.1 * reveal
            reveal_rotation += self.cover_reveal_direction * 7.0 * math.pow(1.0 - reveal, 2.0)
        card = self.get_card_cache(side, scale)
        resting = (
            (reveal == 1.0 or not self.animate_reveal_transform)
            and reveal_rotation == 0.0 and self.hover_progress == 0.0 and self.open_progress == 0.0
        )
        painter.setOpacity(reveal)
        if resting:
            card_key = card.cacheKey()
            if self.resting_card is None or card_key != self.resting_card_key:
                dpr = card.devicePixelRatio()
                pixels = max(1, round(side * reveal_scale * dpr))
                self.resting_card = card.scaled(pixels, pixels)
                self.resting_card.setDevicePixelRatio(dpr)
                self.resting_card_key = card_key
            card_origin = target.center() + (target.topLeft() - target.center()) * reveal_scale
            painter.drawPixmap(card_origin, self.resting_card)
        painter.translate(target.center())
        painter.rotate(reveal_rotation)
        painter.scale(reveal_scale, reveal_scale)
        painter.translate(-target.center().x(), -target.center().y())
        if not resting:
            painter.drawPixmap(target.topLeft(), card)
        if title_width > text_rect.width():
            painter.setPen(QColor("white"))
            painter.setFont(font)
            painter.save()
            painter.setClipRect(text_rect)
            painter.drawText(text_origin - QPointF(self.title_scroll_offset, 0.0), self.name)
            painter.restore()
        if self.hover_progress > 0.002:
            hover_color = QColor(ACCENT_COLOR)
            hover_color.setAlpha(int(round(255 * self.hover_progress)))
            painter.setPen(QPen(hover_color, max(1.0, 4.0 * scale)))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            border_inset = max(0.5, 2.0 * scale)
            painter.drawRoundedRect(target.adjusted(border_inset, border_inset, -border_inset, -border_inset), 6 * scale, 6 * scale)
        if self.delete_hold_progress > 0.0:
            draw_project_delete_icon(painter, delete_rect, self.delete_hold_progress)
        if getattr(self, "search_match", False):
            draw_project_search_highlight(painter, target, scale)
        painter.restore()

    def update(self, *args):
        super().update(*args)
        parent = self.parentWidget()
        if parent is not None and not self.isVisible():
            rect = args[0].translated(self.pos()) if args and isinstance(args[0], QRect) else self.geometry()
            parent.update(rect)

class ProjectListRow(QWidget):
    def __init__(self, text, parent=None):
        super().__init__(parent)
        initialize_project_delete(self, None)
        self.hovered = False
        self.search_match = False
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.row_layout = QHBoxLayout(self)
        self.label = QLabel(text)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.row_layout.addWidget(self.label)
        effect = FastDropShadowEffect(self.label)
        effect.setBlurRadius(12)
        effect.setColor(QColor(0, 0, 0, 150))
        effect.setOffset(0, 3)
        set_manual_shadow(self.label, effect)
        self.reveal_started = 0.0
        self.reveal_opacity = 1.0
        self.reveal_active = False
        self._row_pixmap = None
        self._row_pixmap_key = None
        self.apply_ui_scale()

    def apply_ui_scale(self):
        scale = widget_ui_scale(self)
        self.row_layout.setContentsMargins(
            int(round(10 * scale)),
            int(round(4 * scale)),
            int(round(62 * scale)),
            int(round(4 * scale)),
        )
        self.label.setStyleSheet(scale_stylesheet_dimensions("background: transparent; color: white; font-size: 18px; font-weight: normal; padding: 2px;", scale))
        effect = self.label.graphicsEffect()
        if isinstance(effect, FastDropShadowEffect):
            update_shadow_scale(self, scale)
        self._row_pixmap = None
        self.update()

    def set_text(self, text):
        self.label.setText(text)
        self._row_pixmap = None
        self.update()

    def set_hovered(self, hovered):
        hovered = bool(hovered)
        if self.hovered != hovered:
            self.hovered = hovered
            self.update()

    def start_reveal(self, delay=0.0):
        self.reveal_started = time.perf_counter() + max(0.0, float(delay))
        self.reveal_active = True
        self.reveal_opacity = 0.0
        self.update()
        activate_ui_animation(self)

    def finish_reveal(self):
        self.reveal_active = False
        self.reveal_opacity = 1.0
        self.update()

    def delete_icon_rect(self):
        scale = widget_ui_scale(self)
        size = min(44.0 * scale, max(28.0 * scale, self.height() - 12.0 * scale))
        return QRectF(self.width() - size - 10.0 * scale, (self.height() - size) / 2.0, size, size)

    def advance_ui_animation(self, now):
        active = advance_project_delete_hold(self, now)
        if self.reveal_active:
            linear = min(1.0, max(0.0, (now - self.reveal_started) / 0.22))
            self.reveal_opacity = 1.0 - math.pow(1.0 - linear, 3.0)
            if linear >= 1.0:
                self.finish_reveal()
            else:
                active = True
                self.update()
        return active

    def update(self, *args):
        super().update(*args)
        if self.parentWidget() is not None:
            self.parentWidget().update(self.geometry())

    def paint_row(self, painter, origin):
        if self.reveal_opacity <= 0.0:
            return
        dpr = self.devicePixelRatioF()
        key = (
            self.size(), dpr, self.hovered, self.search_match, self.delete_hold_progress,
            self.label.font().key(), self.label.graphicsEffect().isEnabled(), ACCENT_COLOR,
        )
        if self._row_pixmap is None or self._row_pixmap_key != key:
            pixmap = QPixmap(self.size() * dpr)
            pixmap.setDevicePixelRatio(dpr)
            pixmap.fill(Qt.GlobalColor.transparent)
            self.render(pixmap, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
            self._row_pixmap = pixmap
            self._row_pixmap_key = key
        painter.setOpacity(self.reveal_opacity)
        painter.drawPixmap(origin, self._row_pixmap)
        painter.setOpacity(1.0)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        background = QColor(0, 0, 0, 48 if self.hovered else 28)
        border = QColor(255, 255, 255, 34 if self.hovered else 20)
        painter.setPen(QPen(border, 1))
        painter.setBrush(background)
        radius = max(2.0, 8.0 * widget_ui_scale(self))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        if getattr(self, "search_match", False):
            draw_project_search_highlight(painter, QRectF(self.rect()), widget_ui_scale(self))
        draw_project_delete_icon(painter, self.delete_icon_rect(), self.delete_hold_progress)
        painter.end()

class ProjectListItem(QListWidgetItem):
    def __lt__(self, other):
        return self.sort_rank < other.sort_rank

class ProjectListWidget(SmoothListWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)

    def is_scrolling(self):
        return self.sc_timer.isActive() or self.sc_dragging or self.verticalScrollBar().isSliderDown()

    def repaint_after_scroll(self):
        screen = getattr(self, "project_screen", None)
        backdrop = getattr(screen.editor, "project_select_backdrop", None) if screen is not None else None
        if backdrop is None or screen.item_move_animator.moves or backdrop.background_path():
            super().repaint_after_scroll()

    def paintEvent(self, event):
        screen = getattr(self, "project_screen", None)
        if screen is None or not hasattr(screen.editor, "project_select_backdrop"):
            super().paintEvent(event)
            return
        cover_view = screen.combo_view.currentText() == "Cover View"
        self.executeDelayedItemsLayout()
        viewport = self.viewport()
        painter = QPainter(viewport)
        dirty_region = event.region()
        backdrop = screen.editor.project_select_backdrop
        backdrop.paint_background(painter, viewport)
        moves = screen.item_move_animator.moves
        moving = {widget for widget, _, _ in moves}
        for widget in screen.visible_project_widgets.values():
            if widget not in moving:
                rect = self.visualItemRect(widget.list_item) if cover_view else screen.project_widget_rect(widget.list_item)
                if dirty_region.intersects(rect):
                    self.paint_project_item(painter, widget, rect.topLeft())
        for widget, _, _ in moves:
            rect = widget.geometry()
            if dirty_region.intersects(rect):
                self.paint_project_item(painter, widget, rect.topLeft())
        painter.end()

    def paint_project_item(self, painter, widget, origin):
        if isinstance(widget, ProjectCoverTile):
            widget.paint_cover(painter, origin)
        else:
            widget.paint_row(painter, origin)

class ConfirmationDialog(QDialog):
    def __init__(self, parent, title, message, detail="", detail_bold=False):
        super().__init__(parent)
        scale = widget_global_scale(self)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(max(210, int(round(420 * scale))))
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.MSWindowsFixedSizeDialogHint)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 6)
        text_layout = QVBoxLayout()
        text_layout.setSpacing(5)
        message_label = QLabel(message)
        message_label.setWordWrap(True)
        message_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        text_layout.addWidget(message_label)
        if detail:
            detail_label = QLabel(detail)
            detail_label.setWordWrap(True)
            detail_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            if detail_bold:
                detail_font = detail_label.font()
                detail_font.setBold(True)
                detail_label.setFont(detail_font)
            if not detail_bold:
                detail_color = "#333333" if widget_ui_brightness(self) > 180 else "#C4C4C4"
                detail_label.setStyleSheet(f"color: {detail_color};")
            text_layout.addWidget(detail_label)
        layout.addLayout(text_layout)
        button_layout = QHBoxLayout()
        button_layout.setContentsMargins(0, 8, 0, 0)
        yes_button = QPushButton("Yes")
        no_button = QPushButton("No")
        yes_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        no_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        yes_button.clicked.connect(self.accept)
        no_button.clicked.connect(self.reject)
        button_layout.addWidget(yes_button, 1)
        button_layout.addWidget(no_button, 1)
        layout.addLayout(button_layout)
        fit_compact_popup(self, scale=scale)

    def showEvent(self, event):
        apply_shadows_to_container(self)
        super().showEvent(event)

class StyledWarningDialog(QDialog):
    def __init__(self, parent, title, message):
        super().__init__(parent)
        scale = widget_global_scale(self)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(max(210, int(round(420 * scale))))
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.MSWindowsFixedSizeDialogHint)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 6)
        message_label = QLabel(message)
        message_label.setWordWrap(True)
        message_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(message_label)
        okay = QPushButton("OK")
        okay.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        okay.clicked.connect(self.accept)
        layout.addWidget(okay)
        fit_compact_popup(self, scale=scale)

    def showEvent(self, event):
        apply_shadows_to_container(self)
        super().showEvent(event)

class ProjectDeleteConfirmationDialog(ConfirmationDialog):
    def __init__(self, parent, project_name):
        super().__init__(
            parent,
            "Delete Beatmap",
            "Do you want to permanently delete this beatmap?",
            project_name,
            detail_bold=True,
        )

class ProjectRemovalChoiceDialog(QDialog):
    def __init__(self, parent, project_name):
        super().__init__(parent)
        scale = widget_global_scale(self)
        self.choice = None
        self.setWindowTitle("Remove Beatmap")
        self.setModal(True)
        self.setMinimumWidth(max(210, int(round(420 * scale))))
        self.setWindowFlags(self.windowFlags() | Qt.WindowType.MSWindowsFixedSizeDialogHint)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 6)
        layout.setSpacing(7)
        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(4)
        message_label = QLabel("What do you want to do with this beatmap?")
        message_label.setWordWrap(True)
        message_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        text_layout.addWidget(message_label)
        project_label = QLabel(project_name)
        project_label.setWordWrap(True)
        project_font = project_label.font()
        project_font.setBold(True)
        project_label.setFont(project_font)
        text_layout.addWidget(project_label)
        detail_label = QLabel("Removing it from Project Select keeps all files on your computer.")
        detail_label.setWordWrap(True)
        detail_color = "#333333" if widget_ui_brightness(self) > 180 else "#C4C4C4"
        detail_label.setStyleSheet(scale_stylesheet_dimensions(f"color: {detail_color}; font-size: 10pt;", scale))
        text_layout.addWidget(detail_label)

        layout.addLayout(text_layout)

        remove_button = QPushButton("Remove")
        delete_button = QPushButton("Delete")
        cancel_button = QPushButton("Cancel")
        remove_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        delete_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        cancel_button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        remove_button.clicked.connect(lambda: self.finish_with_choice("remove"))
        delete_button.clicked.connect(lambda: self.finish_with_choice("delete"))
        cancel_button.clicked.connect(self.reject)

        button_layout = QHBoxLayout()
        button_layout.setContentsMargins(0, 5, 0, 0)
        button_layout.addWidget(remove_button, 1)
        button_layout.addWidget(delete_button, 1)
        button_layout.addWidget(cancel_button, 1)
        layout.addLayout(button_layout)
        fit_compact_popup(self, scale=scale)

    def finish_with_choice(self, choice):
        self.choice = choice
        self.accept()

    def showEvent(self, event):
        apply_shadows_to_container(self)
        super().showEvent(event)

class ProjectItemMoveAnimator(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.view = parent.list_widget
        self.moves = []
        self.rotation_directions = {}
        self.started = 0.0
        self.scroll_origin = 0

    def start(self, moves):
        self.finish()
        self.moves = list(moves)
        if not self.moves:
            return
        for widget, start_rect, end_rect in self.moves:
            if isinstance(widget, ProjectCoverTile):
                delta_x = end_rect.x() - start_rect.x()
                delta_y = end_rect.y() - start_rect.y()
                if abs(delta_x) > 1.0 or abs(delta_y) > 1.0:
                    primary_delta = delta_x if abs(delta_x) > 1.0 else delta_y
                    self.rotation_directions[widget] = 1.0 if primary_delta >= 0.0 else -1.0
            widget.setGeometry(start_rect.toRect())
        self.scroll_origin = self.view.verticalScrollBar().value()
        self.started = time.perf_counter()
        activate_ui_animation(self)
        self.view.viewport().update()

    def finish(self):
        had_moves = bool(self.moves)
        scroll_offset = self.scroll_origin - self.view.verticalScrollBar().value()
        for widget, start_rect, end_rect in self.moves:
            try:
                widget.setGeometry(end_rect.translated(0, scroll_offset).toRect())
                if isinstance(widget, ProjectCoverTile):
                    widget.set_sort_rotation(0.0)
            except RuntimeError:
                pass
        self.moves = []
        self.rotation_directions.clear()
        if had_moves:
            self.view.viewport().update()
            self.parent().schedule_visible_cover_update()

    def advance_ui_animation(self, now):
        if not self.moves:
            return False
        linear = min(1.0, max(0.0, (now - self.started) / 0.32))
        shifted = linear - 1.0
        eased = 1.0 + 1.8 * shifted * shifted * shifted + 0.8 * shifted * shifted
        scroll_offset = self.scroll_origin - self.view.verticalScrollBar().value()
        for widget, start_rect, end_rect in self.moves:
            try:
                rect = QRectF(
                    start_rect.x() + (end_rect.x() - start_rect.x()) * eased,
                    start_rect.y() + (end_rect.y() - start_rect.y()) * eased + scroll_offset,
                    start_rect.width() + (end_rect.width() - start_rect.width()) * eased,
                    start_rect.height() + (end_rect.height() - start_rect.height()) * eased,
                )
                widget.setGeometry(rect.toRect())
                if isinstance(widget, ProjectCoverTile):
                    rotation = self.rotation_directions.get(widget, 0.0) * 3.5 * math.sin(math.pi * linear)
                    widget.set_sort_rotation(rotation)
            except RuntimeError:
                pass
        self.view.viewport().update()
        if linear >= 1.0:
            self.finish()
            return False
        return True

class ProjectSelectBackdrop(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._background_pixmap = None
        self._background_cache_key = None

    def invalidate_background(self):
        self._background_cache_key = None
        self.update()

    def hideEvent(self, event):
        self._background_pixmap = None
        self._background_cache_key = None
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        self.paint_background(painter)
        painter.end()

    def background_path(self):
        if float(getattr(self.editor, "background_opacity", 100)) > 0.0:
            return getattr(getattr(self.editor, "timeline", None), "bg_image_path", None)
        return None

    def paint_background(self, painter, viewport=None):
        timeline = getattr(self.editor, "timeline", None)
        color = timeline.col_bg if timeline is not None else QColor(30, 30, 35)
        background_path = self.background_path()
        if not background_path:
            painter.fillRect(painter.viewport(), color)
            return

        dpr = self.devicePixelRatioF()
        opacity = min(1.0, float(getattr(self.editor, "background_opacity", 100)) / 100.0)
        key = (background_path, self.size(), dpr, opacity, color.rgba())
        if key != self._background_cache_key:
            image = load_scaled_display_pixmap(background_path, self, self.width(), self.height())
            background = QPixmap(math.ceil(self.width() * dpr), math.ceil(self.height() * dpr))
            background.setDevicePixelRatio(dpr)
            background.fill(color)
            if image is not None:
                background_painter = QPainter(background)
                background_painter.setOpacity(opacity)
                image_size = image.deviceIndependentSize()
                position = QPointF(
                    (self.width() - image_size.width()) / 2.0,
                    (self.height() - image_size.height()) / 2.0,
                )
                background_painter.drawPixmap(position, image)
                background_painter.end()
            self._background_pixmap = background
            self._background_cache_key = key

        offset = self.mapFromGlobal(viewport.mapToGlobal(QPoint())) if viewport is not None else QPoint()
        painter.drawPixmap(-offset, self._background_pixmap)

class ProjectSelectPresenter(QOpenGLWidget):
    def __init__(self, backdrop):
        super().__init__(backdrop)
        self.setFixedSize(1, 1)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        surface = self.format()
        surface.setSwapInterval(1)
        surface.setSamples(0)
        self.setFormat(surface)
        self.hide()

    def paintGL(self):
        painter = QPainter(self)
        self.parentWidget().paint_background(painter, self)
        painter.end()

def draw_project_search_highlight(painter, rect, scale):
    color = QColor(UI_THEME["accent"])
    painter.setPen(QPen(color, max(1.0, 2.0 * scale)))
    color.setAlpha(45)
    painter.setBrush(color)
    inset = max(1.0, scale)
    painter.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset), 8.0 * scale, 8.0 * scale)

class ProjectSearchBar(SearchBar):
    def __init__(self, screen):
        self.screen = screen
        self.last_query = []
        super().__init__(screen, "Search projects...", "projects")

    def search_scale(self):
        return widget_ui_scale(self.screen)

    def search_brightness(self):
        return 60

    def current_path(self):
        if 0 <= self.current_index < len(self.matches):
            return self.matches[self.current_index]
        return None

    def update_matches(self):
        query = self.input.text().casefold().split()
        current_path = self.current_path() if query == self.last_query else None
        self.last_query = query
        self.matches = [
            project["path"] for project in self.screen.projects_data
            if query and all(term in project["name"].casefold() for term in query)
        ]
        self.current_index = self.matches.index(current_path) if current_path in self.matches else 0 if self.matches else -1
        self.update_counter()
        self.reveal_current()

    def reveal_current(self):
        path = self.current_path()
        for project_path, widget in self.screen.visible_project_widgets.items():
            widget.search_match = project_path == path
            widget.update()
        if path is None:
            self.screen.list_widget.sc_reset_to_native()
        else:
            QTimer.singleShot(0, self.scroll_to_current)

    def scroll_to_current(self):
        screen = self.screen
        if not screen.isVisible() or screen.project_list_loading:
            return
        item = screen.project_items.get(self.current_path())
        if item is None:
            return
        screen.item_move_animator.finish()
        view = screen.list_widget
        view.sc_reset_to_native()
        view.doItemsLayout()
        scrollbar = view.verticalScrollBar()
        center = view.visualItemRect(item).center().y() + scrollbar.value()
        target = center - view.viewport().height() * 0.5
        view.sc_target = float(max(scrollbar.minimum(), min(scrollbar.maximum(), target)))
        view.sc_last_time = time.perf_counter()
        view.sc_timer.start()
        screen.schedule_visible_cover_update()

class StartScreen(QWidget):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAcceptDrops(True)
        
        self.main_layout = QVBoxLayout(self)
        
        icon_path = ""
        base_path = Path(__file__).parent
        icon_name = "icon_pre.png" if PREVIEW_VERSION else "icon.png"
        paths_to_check = [
            base_path / icon_name,
            base_path / "sounds" / icon_name,
            base_path / "icon.png",
            base_path / "sounds" / "icon.png"
        ]
        
        for p in paths_to_check:
            if p.exists():
                icon_path = str(p)
                break
            
        self.lbl_title = QLabel(self)
        self.lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        
        title_effect = FastDropShadowEffect(self.lbl_title)
        title_effect.setBlurRadius(8)
        title_effect.setColor(QColor(0, 0, 0, 200))
        title_effect.setOffset(0, 2)
        set_manual_shadow(self.lbl_title, title_effect)
        self.title_pixmap_source = None
        
        if icon_path:
            from PyQt6.QtGui import QPixmap
            self.title_pixmap_source = QPixmap(icon_path)
        else:
            self.lbl_title.setText("- CBM Editor -")
            
        self.title_spacer = QSpacerItem(0, 180, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.main_layout.addItem(self.title_spacer)
        
        self.ctrl_layout = QHBoxLayout()
        self.lbl_recent = QLabel("Projects")
        self.lbl_recent.setStyleSheet("font-size: 28px; font-weight: bold;")
        
        recent_effect = FastDropShadowEffect(self.lbl_recent)
        recent_effect.setBlurRadius(8)
        recent_effect.setColor(QColor(0, 0, 0, 200))
        recent_effect.setOffset(0, 2)
        set_manual_shadow(self.lbl_recent, recent_effect)
        
        self.ctrl_layout.addWidget(self.lbl_recent)

        self.project_search_padding = QSpacerItem(12, 0, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        self.ctrl_layout.addItem(self.project_search_padding)
        self.project_search_bar = ProjectSearchBar(self)
        self.ctrl_layout.addWidget(self.project_search_bar)
        self.ctrl_layout.addStretch()

        self.lbl_view_as = QLabel("View:")
        view_effect = FastDropShadowEffect(self.lbl_view_as)
        view_effect.setBlurRadius(8)
        view_effect.setColor(QColor(0, 0, 0, 200))
        view_effect.setOffset(0, 2)
        set_manual_shadow(self.lbl_view_as, view_effect)
        self.ctrl_layout.addWidget(self.lbl_view_as)
        self.combo_view = IgnoreWheelComboBox()
        self.combo_view.setObjectName("ProjectViewCombo")
        self.combo_view.setView(SmoothListView(self.combo_view))
        self.combo_view.addItems(["List View", "Cover View"])
        initial_view = getattr(self.editor, "project_view_mode", "Cover View")
        self.combo_view.setCurrentText(initial_view if initial_view in ("List View", "Cover View") else "Cover View")
        self.combo_view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.combo_view.currentIndexChanged.connect(self.on_view_mode_changed)
        self.ctrl_layout.addWidget(self.combo_view)

        self.lbl_sort_by = QLabel("Sort by:")
        
        sort_effect = FastDropShadowEffect(self.lbl_sort_by)
        sort_effect.setBlurRadius(8)
        sort_effect.setColor(QColor(0, 0, 0, 200))
        sort_effect.setOffset(0, 2)
        set_manual_shadow(self.lbl_sort_by, sort_effect)
        
        self.ctrl_layout.addWidget(self.lbl_sort_by)
        self.combo_sort = IgnoreWheelComboBox()
        self.combo_sort.setObjectName("ProjectSortCombo")
        self.combo_sort.setView(SmoothListView(self.combo_sort))
        self.combo_sort.addItems(["Recent", "Name", "Object Amount"])
        self.combo_sort.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.combo_sort.activated.connect(self.sort_project_items)
        self.ctrl_layout.addWidget(self.combo_sort)
        
        self.main_layout.addLayout(self.ctrl_layout)
        
        self.list_widget = ProjectListWidget()
        self.list_widget.project_screen = self
        self.list_widget.itemClicked.connect(self.on_item_click)
        self.list_widget.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.list_widget.setMouseTracking(True)
        self.list_widget.setAcceptDrops(True)
        self.list_widget.viewport().setAcceptDrops(True)
        self.list_widget.itemEntered.connect(self.update_cover_hover)
        self.list_widget.viewport().installEventFilter(self)
        self.list_widget.verticalScrollBar().valueChanged.connect(self.schedule_visible_cover_update)
        self.list_widget.verticalScrollBar().valueChanged.connect(self.update_project_hover_at_cursor)
        self.main_layout.addWidget(self.list_widget)
        self.item_move_animator = ProjectItemMoveAnimator(self)
        
        self.projects_data = []
        self.project_list_generation = 0
        self.project_list_loading = False
        self.project_list_cancel_event = threading.Event()
        self.project_list_thread_pool = QThreadPool(self)
        self.project_list_thread_pool.setMaxThreadCount(2)
        self.project_list_signals = ProjectListLoadSignals(self)
        self.project_list_signals.loaded.connect(self.project_list_loaded)
        self.project_stats_cache = {}
        self.project_stats_generation = 0
        self.project_stats_task_generation = -1
        self.project_stats_cancel_event = threading.Event()
        self.project_stats_thread_pool = QThreadPool(self)
        self.project_stats_thread_pool.setMaxThreadCount(1)
        self.project_stats_signals = ProjectStatsLoadSignals(self)
        self.project_stats_signals.loaded.connect(self.project_note_counts_loaded)
        self.cover_pixmap_cache = {}
        self.cover_pixmap_cache_bytes = 0
        self.pending_cover_requests = set()
        self.cover_request_tiles = {}
        self.cover_load_sequence = 0
        self.cover_commit_sequence = 0
        self.completed_cover_loads = {}
        self.active_cover_animations = set()
        self.pending_cover_animations = []
        self.pending_cover_animation_tiles = set()
        self.preloaded_cover_tiles = set()
        self.cover_enter_sound_counter = 0
        self.visible_cover_tiles = set()
        self.reveal_cover_tiles = set()
        self.managed_cover_tiles = set()
        self.revealed_cover_paths = set()
        self.hovered_cover_item = None
        self.cover_generation = 0
        self.cover_grid_target_size = 0
        self.cover_grid_cell_size = 0
        self.cover_grid_columns = 0
        self.cover_grid_dpr = 0.0
        self.cover_screen_connection = None
        self.cover_thread_pool = QThreadPool(self)
        self.cover_thread_pool.setMaxThreadCount(5)
        self.cover_cancel_event = threading.Event()
        self.project_tiles = {}
        self.project_items = {}
        self.project_data_by_path = {}
        self.visible_project_widgets = {}
        self.pending_project_open = False
        self.active_delete_widget = None
        self.delete_pointer_captured = False
        self.cover_load_signals = ProjectCoverLoadSignals(self)
        self.cover_load_signals.loaded.connect(self.cover_loaded)
        self.cover_resize_timer = QTimer(self)
        self.cover_resize_timer.setSingleShot(True)
        self.cover_resize_timer.setInterval(60)
        self.cover_resize_timer.timeout.connect(self.update_cover_grid_geometry)
        self.visible_cover_timer = QTimer(self)
        self.visible_cover_timer.setSingleShot(True)
        self.visible_cover_timer.timeout.connect(self.update_visible_covers)
        self.cover_reveal_timer = QTimer(self)
        self.cover_reveal_timer.setSingleShot(True)
        self.cover_reveal_timer.timeout.connect(self.start_next_cover_animation)
        self.project_metadata_timer = QTimer(self)
        self.project_metadata_timer.setSingleShot(True)
        self.project_metadata_timer.setInterval(60)
        self.project_metadata_timer.timeout.connect(self.update_hovered_project_metadata)
        self.project_preview_hover_path = None
        self.project_preview_hover_started = 0.0
        self.project_preview_attempted_path = None
        self.project_preview_active_path = None
        self.project_preview_stream = None
        self.project_preview_start_ms = 0.0
        self.project_preview_level = 0.0
        self.project_preview_target = 0.0
        self.project_preview_last_frame = time.perf_counter()
        self.project_preview_external_drag_active = False
        self.apply_ui_scale()

    def apply_ui_scale(self):
        scale = widget_ui_scale(self)
        margin = max(4, int(round(50 * scale)))
        self.main_layout.setContentsMargins(margin, margin, margin, max(4, int(round(24 * scale))))
        self.main_layout.setSpacing(max(2, int(round(20 * scale))))
        self.title_spacer.changeSize(0, max(1, int(round(180 * scale))), QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.main_layout.invalidate()
        QTimer.singleShot(0, self.position_title)
        self.ctrl_layout.setSpacing(max(2, int(round(6 * scale))))
        self.ctrl_layout.setContentsMargins(0, 0, max(4, int(round(8 * scale))), 0)
        control_height = max(17, int(round(34 * scale)))
        self.combo_view.setFixedHeight(control_height)
        self.combo_sort.setFixedHeight(control_height)
        self.project_search_padding.changeSize(max(1, int(round(12 * scale))), 0, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        self.project_search_bar.setFixedWidth(max(160, int(round(320 * scale))))
        self.project_search_bar.apply_ui_scale()
        label_font_size = 9.0 * scale
        self.lbl_view_as.setStyleSheet(f"color: white; font-size: {label_font_size:.2f}pt;")
        self.lbl_sort_by.setStyleSheet(f"color: white; font-size: {label_font_size:.2f}pt;")
        if self.title_pixmap_source is None or self.title_pixmap_source.isNull():
            self.lbl_title.setStyleSheet(scale_stylesheet_dimensions(f"font-size: 48px; font-weight: bold; color: {UI_THEME['accent']};", scale))
        self.position_title()
        self.update_theme()
        for tile in self.list_widget.findChildren(ProjectCoverTile):
            tile.card_cache = None
            tile.card_cache_key = None
            tile.paint_layout_cache = None
            tile.title_scroll_geometry = 0
            tile.update()
        for row in self.list_widget.findChildren(ProjectListRow):
            row.apply_ui_scale()
        if self.combo_view.currentText() == "List View":
            row_height = self.project_list_row_height()
            for index in range(self.list_widget.count()):
                self.list_widget.item(index).setSizeHint(QSize(0, row_height))
            self.list_widget.doItemsLayout()
            if self.isVisible():
                self.schedule_visible_cover_update()
        self.cover_grid_target_size = 0
        self.cover_resize_timer.start(0)
        update_shadow_scale(self, scale)

    def position_title(self):
        scale = widget_ui_scale(self)
        margin = self.main_layout.contentsMargins().left()
        if self.title_pixmap_source is not None and not self.title_pixmap_source.isNull():
            large_size = max(1, int(round(220 * scale)))
            left_limit = (
                margin + self.lbl_recent.sizeHint().width()
                + self.project_search_padding.sizeHint().width()
                + self.project_search_bar.width()
                + 2 * self.ctrl_layout.spacing()
                + max(4, int(round(16 * scale)))
            )
            right_controls = (
                self.lbl_view_as.sizeHint().width()
                + self.combo_view.sizeHint().width()
                + self.lbl_sort_by.sizeHint().width()
                + self.combo_sort.sizeHint().width()
                + 3 * self.ctrl_layout.spacing()
                + self.ctrl_layout.contentsMargins().right()
            )
            right_limit = self.width() - margin - right_controls - max(4, int(round(16 * scale)))
            centered_left = (self.width() - large_size) // 2
            size = large_size if centered_left >= left_limit and centered_left + large_size <= right_limit else max(1, int(round(160 * scale)))
            current_pixmap = self.lbl_title.pixmap()
            if current_pixmap is None or current_pixmap.width() != size:
                self.lbl_title.setPixmap(self.title_pixmap_source.scaled(
                    size,
                    size,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                ))
        self.lbl_title.resize(self.lbl_title.sizeHint())
        title_top = self.main_layout.contentsMargins().top()
        self.lbl_title.move((self.width() - self.lbl_title.width()) // 2, max(0, title_top))

    def project_list_row_height(self):
        return max(42, int(round(94 * widget_ui_scale(self))))

    def update_theme(self):
        if not hasattr(self, 'editor'): return
        backdrop = getattr(self.editor, 'project_select_backdrop', None)
        if backdrop is not None:
            backdrop.invalidate_background()
        
        text_color = "white"

        scale = widget_ui_scale(self)
        self.lbl_recent.setStyleSheet(scale_stylesheet_dimensions(f"font-size: 28px; font-weight: bold; color: {text_color};", scale))
        self.lbl_view_as.setStyleSheet(f"color: {text_color}; font-size: {9.0 * scale:.2f}pt;")
        self.lbl_sort_by.setStyleSheet(f"color: {text_color}; font-size: {9.0 * scale:.2f}pt;")
        self.project_search_bar.apply_ui_scale()
        self.apply_project_view_style()

        self.list_widget.verticalScrollBar().setProperty("transparentTrack", False)
        self.list_widget.verticalScrollBar().setStyleSheet(
            f"QScrollBar:vertical {{ background-color: rgba(0, 0, 0, 90); width: {max(4, int(round(12 * scale)))}px; border: none; margin: 0px; }}"
            f"QScrollBar::handle:vertical {{ background-color: {ACCENT_COLOR}; min-height: {max(12, int(round(36 * scale)))}px; border-radius: {max(2, int(round(6 * scale)))}px; margin: {max(1, int(round(scale)))}px; }}"
            f"QScrollBar::handle:vertical:hover {{ background-color: {ACCENT_HOVER}; }}"
            f"QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; border: none; background: transparent; background-color: transparent; }}"
            f"QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; background-color: transparent; border: none; }}"
        )
        for tile in self.list_widget.findChildren(ProjectCoverTile):
            tile.update()

    def apply_project_view_style(self):
        scale = widget_ui_scale(self)
        if self.combo_view.currentText() == "Cover View":
            self.list_widget.setStyleSheet(scale_stylesheet_dimensions(
                "QListWidget { background: transparent; background-color: transparent; border: none; padding: 8px; outline: 0; }"
                "QListWidget::viewport { background: transparent; background-color: transparent; border: none; }"
                "QListWidget::item { background: transparent; border: none; margin: 0px; }"
                "QListWidget::item:hover { background: transparent; border: none; }"
                "QListWidget::item:selected { background: transparent; border: none; }"
                "QListWidget::item:selected:hover { background: transparent; border: none; }"
            , scale))
        else:
            self.list_widget.setStyleSheet(scale_stylesheet_dimensions(
                "QListWidget { background: transparent; background-color: transparent; border: none; padding: 10px 24px 10px 10px; font-size: 18px; outline: 0; color: white; }"
                "QListWidget::viewport { background: transparent; background-color: transparent; border: none; }"
                "QListWidget::item { background: transparent; padding: 6px; margin: 4px 10px 4px 0px; border: none; color: white; }"
                "QListWidget::item:hover { background: transparent; border: none; }"
                "QListWidget::item:selected { background: transparent; color: white; border: none; }"
                "QListWidget::item:selected:!active { background: transparent; color: white; border: none; }"
                "QListWidget::item:selected:hover { background: transparent; color: white; border: none; }"
            , scale))

    @staticmethod
    def find_project_cover(project_path):
        for extension in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
            path = project_path / f"cover{extension}"
            if path.is_file():
                return path
        return Path(__file__).resolve().parent / "sounds" / "no_cover.jpg"

    def on_view_mode_changed(self, index=0):
        mode = self.combo_view.currentText()
        if mode not in ("List View", "Cover View"):
            mode = "Cover View"
        self.editor.project_view_mode = mode
        if mode == "List View":
            self.cover_generation += 1
            self.pending_cover_requests.clear()
            self.cover_request_tiles.clear()
            self.cover_load_sequence = 0
            self.cover_commit_sequence = 0
            self.completed_cover_loads.clear()
            self.preloaded_cover_tiles.clear()
            self.cover_thread_pool.clear()
        if getattr(self.editor, '_is_initialized', False):
            self.editor.config_save_timer.start()
        self.populate_list()

    def configure_project_view(self):
        cover_view = self.combo_view.currentText() == "Cover View"
        self.list_widget.setViewMode(QListView.ViewMode.IconMode if cover_view else QListView.ViewMode.ListMode)
        self.list_widget.setFlow(QListView.Flow.LeftToRight if cover_view else QListView.Flow.TopToBottom)
        self.list_widget.setWrapping(cover_view)
        self.list_widget.setMovement(QListView.Movement.Static)
        self.list_widget.setResizeMode(QListView.ResizeMode.Adjust)
        self.list_widget.setUniformItemSizes(cover_view)
        self.list_widget.setSpacing(0)
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        if not cover_view:
            self.list_widget.setGridSize(QSize())
        self.apply_project_view_style()

    def update_cover_grid_geometry(self):
        if self.combo_view.currentText() != "Cover View":
            return
        viewport_width = max(1, self.list_widget.viewport().width())
        scale = widget_ui_scale(self)
        target_width = max(72, int(round(240 * scale)))
        scale_preference = max(0.5, min(1.5, float(getattr(self.editor, "global_scale_preference", 1.0))))
        maximum_columns = max(1, int(round(5.0 / scale_preference)))
        columns = min(maximum_columns, max(1, viewport_width // target_width))
        cell_width = max(64, (viewport_width - max(2, int(round(6 * scale))) * columns) // columns)
        item_width = max(52, cell_width - max(8, int(round(28 * scale))))
        item_size = QSize(cell_width, cell_width)
        dpr = max(1.0, float(self.devicePixelRatioF()))
        if (
            item_width != self.cover_grid_target_size
            or columns != self.cover_grid_columns
            or abs(dpr - self.cover_grid_dpr) > 0.001
        ):
            self.cover_grid_target_size = item_width
            self.cover_grid_columns = columns
            self.cover_grid_dpr = dpr
            self.cover_generation += 1
            self.pending_cover_requests.clear()
            self.cover_request_tiles.clear()
            self.cover_load_sequence = 0
            self.cover_commit_sequence = 0
            self.completed_cover_loads.clear()
            self.preloaded_cover_tiles.clear()
            self.cover_thread_pool.clear()
            for tile in self.visible_project_widgets.values():
                if not isinstance(tile, ProjectCoverTile):
                    continue
                try:
                    tile.release_cover()
                except RuntimeError:
                    pass
        if self.cover_grid_cell_size != cell_width:
            self.list_widget.setGridSize(QSize(cell_width, cell_width))
            self.cover_grid_cell_size = cell_width
            for index in range(self.list_widget.count()):
                self.list_widget.item(index).setSizeHint(item_size)
            self.list_widget.doItemsLayout()
        self.schedule_visible_cover_update()

    def schedule_visible_cover_update(self, value=0):
        self.visible_cover_timer.start(0)

    def request_cover_pixmap(self, tile, target_size):
        cover_path = Path(tile.cover_path)
        try:
            stat = cover_path.stat()
            dpr = max(1.0, float(self.devicePixelRatioF()))
            pixel_size = max(1, int(round(target_size * dpr)))
            signature = (
                self.cover_generation,
                str(cover_path),
                stat.st_mtime_ns,
                stat.st_size,
                pixel_size,
                dpr,
                id(tile),
                self.cover_load_sequence,
            )
            self.cover_load_sequence += 1
        except OSError:
            tile.set_cover_pixmap(QPixmap())
            return
        tile.cover_request_key = signature
        self.cover_request_tiles[signature] = tile
        cache_key = signature[1:6]
        cached = self.cover_pixmap_cache.pop(cache_key, None)
        if cached is not None:
            self.cover_pixmap_cache[cache_key] = cached
            self.completed_cover_loads[signature[7]] = (signature, cached)
            self.drain_completed_cover_loads()
            return
        if signature in self.pending_cover_requests:
            return
        self.pending_cover_requests.add(signature)
        self.cover_thread_pool.start(ProjectCoverLoadTask(
            signature,
            cover_path,
            pixel_size,
            self.cover_load_signals,
            self.cover_cancel_event,
        ))

    def cover_loaded(self, signature, image):
        if not signature or signature[0] != self.cover_generation:
            return
        self.completed_cover_loads[signature[7]] = (signature, image)
        self.drain_completed_cover_loads()

    def drain_completed_cover_loads(self):
        while self.cover_commit_sequence in self.completed_cover_loads:
            completed_signature, completed_cover = self.completed_cover_loads.pop(self.cover_commit_sequence)
            self.cover_commit_sequence += 1
            self.commit_cover_load(completed_signature, completed_cover)

    def commit_cover_load(self, signature, cover):
        self.pending_cover_requests.discard(signature)
        tile = self.cover_request_tiles.pop(signature, None)
        if isinstance(cover, QPixmap):
            pixmap = cover
        else:
            pixmap = QPixmap.fromImage(cover)
            if not pixmap.isNull():
                pixmap.setDevicePixelRatio(signature[5])
        cache_key = signature[1:6]
        previous = self.cover_pixmap_cache.pop(cache_key, None)
        if previous is not None:
            self.cover_pixmap_cache_bytes -= previous.width() * previous.height() * 4
        self.cover_pixmap_cache[cache_key] = pixmap
        self.cover_pixmap_cache_bytes += pixmap.width() * pixmap.height() * 4
        while len(self.cover_pixmap_cache) > 256 or (self.cover_pixmap_cache_bytes > 64 * 1024 * 1024 and len(self.cover_pixmap_cache) > 1):
            oldest_key = next(iter(self.cover_pixmap_cache))
            oldest = self.cover_pixmap_cache.pop(oldest_key)
            self.cover_pixmap_cache_bytes -= oldest.width() * oldest.height() * 4
        if tile is not None and tile.cover_request_key == signature:
            tile.set_cover_pixmap(pixmap)
            self.commit_cover_tile(tile)

    def cover_tile_key(self, tile):
        return str(getattr(tile, "project_path", tile.cover_path))

    def reveal_cover_immediately(self, tile):
        self.revealed_cover_paths.add(self.cover_tile_key(tile))
        tile.set_cover_reveal_progress(1.0)

    def commit_cover_tile(self, tile):
        if self.cover_tile_key(tile) in self.revealed_cover_paths:
            tile.set_cover_reveal_progress(1.0)
        elif self.is_cover_tile_visible(tile):
            self.queue_cover_animation(tile)
        else:
            self.preloaded_cover_tiles.add(tile)

    def queue_cover_animation(self, tile):
        if tile.cover_pixmap is None or tile.cover_reveal_progress >= 1.0:
            return
        if self.cover_tile_key(tile) in self.revealed_cover_paths:
            tile.set_cover_reveal_progress(1.0)
            return
        if tile in self.active_cover_animations or tile in self.pending_cover_animation_tiles:
            return
        self.pending_cover_animations.append(tile)
        self.pending_cover_animation_tiles.add(tile)
        if not self.cover_reveal_timer.isActive():
            self.cover_reveal_timer.start(0)

    def start_next_cover_animation(self):
        while self.pending_cover_animations:
            tile = self.pending_cover_animations.pop(0)
            self.pending_cover_animation_tiles.discard(tile)
            if not self.is_cover_tile_visible(tile):
                continue
            self.start_cover_animation(tile)
            break
        if self.pending_cover_animations:
            self.cover_reveal_timer.start(20)

    def start_cover_animation(self, tile):
        if tile.cover_pixmap is None or tile.cover_pixmap.isNull():
            self.reveal_cover_immediately(tile)
            return
        if (
            tile in self.active_cover_animations
            or tile.cover_reveal_progress >= 1.0
            or not self.is_cover_tile_visible(tile)
        ):
            return
        tile.cover_reveal_started = time.perf_counter()
        tile.animate_reveal_transform = not self.list_widget.is_scrolling()
        self.active_cover_animations.add(tile)
        self.cover_enter_sound_counter += 1
        if self.cover_enter_sound_counter % 2 == 0:
            self.editor.play_project_cover_enter_sound()

    def update_cover_animations(self):
        if self.visible_cover_timer.isActive():
            self.visible_cover_timer.stop()
            self.update_visible_covers()
        now = time.perf_counter()
        self.update_project_audio_preview(now)
        for tile in tuple(self.active_cover_animations):
            try:
                if tile.cover_pixmap is None:
                    self.active_cover_animations.discard(tile)
                    continue
                linear = max(0.0, min(1.0, (now - tile.cover_reveal_started) / 0.24))
                tile.set_cover_reveal_progress(1.0 - math.pow(1.0 - linear, 3.0))
                if linear >= 1.0:
                    self.active_cover_animations.discard(tile)
                    self.revealed_cover_paths.add(self.cover_tile_key(tile))
            except RuntimeError:
                self.active_cover_animations.discard(tile)
        if not self.active_cover_animations and not self.pending_cover_animations:
            for tile in tuple(self.preloaded_cover_tiles):
                try:
                    if self.is_cover_tile_visible(tile):
                        self.queue_cover_animation(tile)
                    else:
                        self.reveal_cover_immediately(tile)
                except RuntimeError:
                    pass
            self.preloaded_cover_tiles.clear()
        for tile in tuple(self.visible_cover_tiles):
            try:
                tile.update_title_scroll(now)
            except RuntimeError:
                self.visible_cover_tiles.discard(tile)

    def visible_project_range(self, margin=None):
        item_count = self.list_widget.count()
        if not item_count:
            return 0, 0
        viewport_rect = self.list_widget.viewport().rect()
        low = 0
        high = item_count
        while low < high:
            middle = (low + high) // 2
            rect = self.list_widget.visualItemRect(self.list_widget.item(middle))
            if rect.bottom() < viewport_rect.top():
                low = middle + 1
            else:
                high = middle
        first = low
        low = first
        high = item_count
        while low < high:
            middle = (low + high) // 2
            rect = self.list_widget.visualItemRect(self.list_widget.item(middle))
            if rect.top() <= viewport_rect.bottom():
                low = middle + 1
            else:
                high = middle
        last = low
        if margin is None:
            margin = self.cover_grid_columns if self.combo_view.currentText() == "Cover View" else 1
        return max(0, first - margin), min(item_count, last + margin)

    def project_widget_for_item(self, item):
        if item is None:
            return None
        return self.visible_project_widgets.get(item.data(Qt.ItemDataRole.UserRole))

    def project_widget_rect(self, item):
        rect = self.list_widget.visualItemRect(item)
        if self.combo_view.currentText() == "Cover View":
            return rect
        scale = widget_ui_scale(self)
        padding = max(1, int(round(6 * scale)))
        top = padding + max(1, int(round(4 * scale)))
        right = padding + max(1, int(round(10 * scale)))
        return rect.adjusted(padding, top, -right, -top)

    def update_visible_project_widgets(self, keep_existing=False, project_range=None):
        if self.project_list_loading:
            return set()
        first, last = self.visible_project_range() if project_range is None else project_range
        visible_paths = set()
        cover_view = self.combo_view.currentText() == "Cover View"
        sort_mode = self.combo_sort.currentText()
        viewport = self.list_widget.viewport()
        for index in range(first, last):
            item = self.list_widget.item(index)
            path = item.data(Qt.ItemDataRole.UserRole)
            project = self.project_data_by_path.get(path)
            if project is None:
                continue
            visible_paths.add(path)
            widget = self.visible_project_widgets.get(path)
            if widget is None:
                if cover_view:
                    object_count = project["notes"] if sort_mode == "Object Amount" else None
                    widget = ProjectCoverTile(project["name"], project["cover_path"], object_count, viewport)
                    self.project_tiles[path] = widget
                else:
                    display_text = project["name"]
                    if sort_mode == "Object Amount":
                        display_text += f"  ({project['notes']} objects)"
                    widget = ProjectListRow(display_text, viewport)
                widget.project_path = path
                widget.search_match = path == self.project_search_bar.current_path()
                widget.list_item = item
                widget.delete_callback = lambda project_path=path, target=widget: self.confirm_project_delete(project_path, target)
                self.visible_project_widgets[path] = widget
                widget.setGeometry(self.project_widget_rect(item))
                if not cover_view:
                    widget.update()
                if item is self.hovered_cover_item:
                    widget.set_hovered(True)
            elif not keep_existing:
                rect = self.project_widget_rect(item)
                if widget.geometry() != rect:
                    widget.setGeometry(rect)
        if not keep_existing:
            for path in tuple(self.visible_project_widgets):
                if path in visible_paths:
                    continue
                widget = self.visible_project_widgets.pop(path)
                if isinstance(widget, ProjectCoverTile):
                    widget.release_cover()
                    self.project_tiles.pop(path, None)
                    self.visible_cover_tiles.discard(widget)
                    self.active_cover_animations.discard(widget)
                    self.pending_cover_animation_tiles.discard(widget)
                    self.preloaded_cover_tiles.discard(widget)
                    self.managed_cover_tiles.discard(widget)
                widget.hide()
                widget.deleteLater()
            if self.pending_cover_animations:
                self.pending_cover_animations = [
                    tile for tile in self.pending_cover_animations
                    if tile.project_path in visible_paths
                ]
        return visible_paths

    def set_project_audio_preview_hover(self, project_path):
        path = str(project_path) if project_path else None
        if path == self.project_preview_hover_path:
            return
        self.project_preview_hover_path = path
        self.project_preview_hover_started = time.perf_counter()
        self.project_preview_attempted_path = None
        if path != self.project_preview_active_path:
            self.project_preview_target = 0.0

    def resolve_project_audio_preview(self, project_path):
        try:
            project_root = Path(project_path).resolve(strict=True)
        except OSError:
            return None, None, None
        project = next((item for item in self.projects_data if item["path"] == str(project_path)), None)
        map_files = project["map_files"] if project else ()
        title = project["name"] if project else project_root.name
        audio_filename = None
        preview_time = None
        for map_file in map_files:
            current_section = ""
            title_value = ""
            title_unicode = ""
            candidate_audio = None
            candidate_preview_time = None
            try:
                with open(map_file, "r", encoding="utf-8-sig") as handle:
                    for raw_line in handle:
                        line = raw_line.strip()
                        if line.startswith("[") and line.endswith("]"):
                            current_section = line
                            if current_section in ("[Events]", "[TimingPoints]", "[HitObjects]") and candidate_audio:
                                break
                            continue
                        if ":" not in line:
                            continue
                        key, value = line.split(":", 1)
                        value = value.strip()
                        if current_section == "[General]":
                            if key.strip() == "AudioFilename":
                                candidate_audio = value.strip('"')
                            elif key.strip() == "PreviewTime":
                                try:
                                    candidate_preview_time = int(value)
                                except (TypeError, ValueError, OverflowError):
                                    candidate_preview_time = None
                        elif current_section == "[Metadata]":
                            if key.strip() == "Title":
                                title_value = value
                            elif key.strip() == "TitleUnicode":
                                title_unicode = value
            except (OSError, UnicodeError):
                continue
            if title_unicode or title_value:
                title = title_unicode or title_value
            if candidate_audio:
                audio_filename = candidate_audio
                preview_time = candidate_preview_time
                break
        if audio_filename:
            try:
                audio_path = (project_root / audio_filename).resolve(strict=True)
                audio_path.relative_to(project_root)
                if audio_path.is_file():
                    return audio_path, title, preview_time
            except (OSError, ValueError):
                pass
        supported = {".mp3", ".wav", ".ogg", ".flac", ".opus", ".m4a", ".aac", ".wma", ".alac", ".aiff", ".aif"}
        try:
            for audio_path in sorted(project_root.iterdir(), key=lambda item: item.name.casefold()):
                if audio_path.is_file() and audio_path.suffix.lower() in supported:
                    return audio_path, title, preview_time
        except OSError:
            pass
        return None, title, preview_time

    def start_project_audio_preview(self, project_path):
        self.project_preview_attempted_path = project_path
        audio_path, title, preview_time = self.resolve_project_audio_preview(project_path)
        if audio_path is None:
            return
        stream = None
        try:
            stream = get_audio_engine().load_stream(audio_path, prescan=False)
            length_ms = max(0.0, stream.get_length_ms())
            preview_ms = preview_time * 1000.0 if preview_time is not None else -1.0
            start_ms = preview_ms if 0.0 <= preview_ms <= length_ms else length_ms * 0.15
            stream.set_volume(0.0)
            if not stream.play_from_ms(start_ms):
                stream.free()
                return
            self.project_preview_stream = stream
            self.project_preview_active_path = project_path
            self.project_preview_start_ms = start_ms
            self.project_preview_level = 0.0
            self.project_preview_target = 1.0
            self.editor.save_toast.show_message(f"Now Playing: {title}")
        except (AudioError, OSError, ValueError):
            if stream is not None:
                try:
                    stream.free()
                except AudioError:
                    pass

    def release_project_audio_preview(self):
        stream = self.project_preview_stream
        if stream is not None:
            try:
                stream.stop()
                stream.free()
            except AudioError:
                pass
        self.project_preview_stream = None
        self.project_preview_active_path = None
        self.project_preview_start_ms = 0.0
        self.project_preview_level = 0.0
        self.project_preview_target = 0.0

    def project_audio_preview_dragging(self):
        if self.project_preview_external_drag_active:
            return True
        if getattr(self.list_widget, "sc_dragging", False):
            return True
        scroll_bar = self.list_widget.verticalScrollBar()
        return bool(scroll_bar and scroll_bar.isSliderDown())

    def suspend_project_audio_preview_for_drag(self, now=None):
        now = time.perf_counter() if now is None else now
        self.project_preview_hover_started = now
        self.project_preview_attempted_path = None
        self.project_preview_target = 0.0

    def update_project_audio_preview(self, now):
        dt = min(0.05, max(0.0, now - self.project_preview_last_frame))
        self.project_preview_last_frame = now
        dragging = self.project_audio_preview_dragging()
        if dragging:
            self.suspend_project_audio_preview_for_drag(now)
        hover_ready = (
            not dragging
            and self.project_preview_hover_path is not None
            and now - self.project_preview_hover_started >= 2.0
        )
        if (
            hover_ready
            and self.project_preview_stream is None
            and self.project_preview_attempted_path != self.project_preview_hover_path
        ):
            self.start_project_audio_preview(self.project_preview_hover_path)
        stream = self.project_preview_stream
        if stream is None:
            return
        should_play = hover_ready and self.project_preview_hover_path == self.project_preview_active_path
        self.project_preview_target = 1.0 if should_play else 0.0
        step = dt / 0.5
        if self.project_preview_level < self.project_preview_target:
            self.project_preview_level = min(self.project_preview_target, self.project_preview_level + step)
        elif self.project_preview_level > self.project_preview_target:
            self.project_preview_level = max(self.project_preview_target, self.project_preview_level - step)
        try:
            stream.set_volume(self.project_preview_level * self.editor.get_effective_music_volume())
            if should_play and not stream.get_busy():
                stream.play_from_ms(self.project_preview_start_ms)
        except AudioError:
            self.release_project_audio_preview()
            return
        if not should_play and self.project_preview_level <= 0.0:
            self.release_project_audio_preview()

    def update_visible_covers(self):
        if self.project_list_loading or not self.list_widget.isVisible():
            return
        keep_existing = bool(self.item_move_animator.moves)
        if self.combo_view.currentText() != "Cover View":
            self.update_visible_project_widgets(keep_existing)
            return
        first, last = self.visible_project_range(margin=0)
        item_count = self.list_widget.count()
        margin = self.cover_grid_columns
        self.update_visible_project_widgets(
            keep_existing, (max(0, first - margin), min(item_count, last + margin)),
        )
        visible_rect = self.list_widget.viewport().rect()
        target_size = min(768, max(192, self.cover_grid_target_size))
        visible_tiles = set()
        reveal_tiles = []
        preload_tiles = []
        preload_tile_set = set()
        columns = max(1, margin)

        def item_rect(index):
            item = self.list_widget.item(index)
            return self.list_widget.visualItemRect(item) if item is not None else QRect()

        while first < last and not item_rect(first).intersects(visible_rect):
            first += 1
        if first == last:
            return
        while not item_rect(last - 1).intersects(visible_rect):
            last -= 1

        first_index = max(0, first - columns)
        last_index = min(item_count, last + columns)
        for index in range(first_index, last_index):
            item = self.list_widget.item(index)
            tile = self.project_widget_for_item(item)
            if not isinstance(tile, ProjectCoverTile):
                continue
            if self.list_widget.visualItemRect(item).intersects(visible_rect):
                visible_tiles.add(tile)
                reveal_tiles.append(tile)
            if tile not in preload_tile_set:
                preload_tiles.append(tile)
                preload_tile_set.add(tile)
        if (
            len(self.pending_cover_requests) > max(24, 2 * len(preload_tiles))
            and preload_tile_set != self.managed_cover_tiles
        ):
            self.cover_generation += 1
            self.pending_cover_requests.clear()
            self.cover_request_tiles.clear()
            self.cover_load_sequence = 0
            self.cover_commit_sequence = 0
            self.completed_cover_loads.clear()
            self.cover_thread_pool.clear()
            for tile in self.visible_project_widgets.values():
                if isinstance(tile, ProjectCoverTile) and tile.cover_pixmap is None:
                    tile.cover_request_key = None
        for tile in preload_tiles:
            if tile.cover_pixmap is None and tile.cover_request_key is None:
                self.request_cover_pixmap(tile, target_size)
        released_tiles = self.managed_cover_tiles - preload_tile_set
        for tile in tuple(released_tiles):
            try:
                tile.release_cover()
            except RuntimeError:
                self.visible_cover_tiles.discard(tile)
            self.active_cover_animations.discard(tile)
            self.pending_cover_animation_tiles.discard(tile)
            self.preloaded_cover_tiles.discard(tile)
        if released_tiles:
            self.pending_cover_animations = [
                tile for tile in self.pending_cover_animations
                if tile not in released_tiles
            ]
        self.managed_cover_tiles = preload_tile_set
        self.visible_cover_tiles = visible_tiles
        self.reveal_cover_tiles = set(reveal_tiles)
        for tile in reveal_tiles:
            if tile.cover_pixmap is not None and tile.cover_reveal_progress < 1.0:
                if self.cover_tile_key(tile) in self.revealed_cover_paths:
                    tile.set_cover_reveal_progress(1.0)
                    continue
                if tile in self.preloaded_cover_tiles:
                    self.preloaded_cover_tiles.discard(tile)
                    if self.active_cover_animations or self.pending_cover_animations:
                        self.queue_cover_animation(tile)
                    else:
                        self.reveal_cover_immediately(tile)
                else:
                    self.queue_cover_animation(tile)

    def is_cover_tile_visible(self, tile):
        viewport = self.list_widget.viewport()
        card = tile.card_target_rect()
        top_left = tile.mapTo(viewport, card.topLeft().toPoint())
        card_rect = QRectF(top_left.x(), top_left.y(), card.width(), card.height())
        intersection = card_rect.intersected(QRectF(viewport.rect()))
        return intersection.width() * intersection.height() >= card.width() * card.height() * 0.08

    def update_cover_hover(self, item):
        if item is self.hovered_cover_item:
            return
        previous = self.hovered_cover_item
        self.hovered_cover_item = item
        animate = not self.list_widget.is_scrolling()
        if previous is not None:
            previous_tile = self.project_widget_for_item(previous)
            if isinstance(previous_tile, ProjectCoverTile):
                previous_tile.set_hovered(False, animate)
            elif isinstance(previous_tile, ProjectListRow):
                previous_tile.set_hovered(False)
        if item is not None:
            tile = self.project_widget_for_item(item)
            if isinstance(tile, ProjectCoverTile):
                tile.set_hovered(True, animate)
            elif isinstance(tile, ProjectListRow):
                tile.set_hovered(True)
            path = item.data(Qt.ItemDataRole.UserRole)
            self.set_project_audio_preview_hover(path)
        else:
            self.set_project_audio_preview_hover(None)
        self.project_metadata_timer.start()

    def update_hovered_project_metadata(self):
        if not self.isVisible():
            return
        path = self.project_preview_hover_path
        if path:
            self.editor.preview_metadata_for_path(path)
        else:
            self.editor.clear_project_metadata_preview()

    def update_project_hover_at_cursor(self, value=0):
        if self.project_metadata_timer.isActive():
            self.project_metadata_timer.start()
        viewport = self.list_widget.viewport()
        if not viewport.underMouse():
            self.update_cover_hover(None)
            return
        local_pos = viewport.mapFromGlobal(QCursor.pos())
        self.update_cover_hover(self.list_widget.itemAt(local_pos))

    def eventFilter(self, watched, event):
        if watched is self.list_widget.viewport():
            event_type = event.type()
            if event_type in (QEvent.Type.DragEnter, QEvent.Type.DragMove):
                if self.project_folders_from_mime_data(event.mimeData()):
                    self.project_preview_external_drag_active = True
                    self.suspend_project_audio_preview_for_drag()
                    event.acceptProposedAction()
                    return True
            elif event_type == QEvent.Type.Drop:
                project_paths = self.project_folders_from_mime_data(event.mimeData())
                if project_paths:
                    self.project_preview_external_drag_active = False
                    event.acceptProposedAction()
                    self.add_dropped_projects(project_paths)
                    return True
            elif event_type == QEvent.Type.DragLeave:
                self.project_preview_external_drag_active = False
                self.suspend_project_audio_preview_for_drag()
            elif event_type == QEvent.Type.Leave:
                self.update_cover_hover(None)
                if self.active_delete_widget is not None:
                    try:
                        cancel_project_delete_hold(self.active_delete_widget)
                    except RuntimeError:
                        pass
                    self.active_delete_widget = None
            elif event_type == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self.delete_pointer_captured = False
                item = self.list_widget.itemAt(event.position().toPoint())
                widget = self.project_widget_for_item(item)
                if widget is not None and hasattr(widget, 'delete_icon_rect'):
                    local_pos = widget.mapFrom(self.list_widget.viewport(), event.position().toPoint())
                    if widget.delete_icon_rect().adjusted(-5.0, -5.0, 5.0, 5.0).contains(QPointF(local_pos)):
                        self.delete_pointer_captured = True
                        self.active_delete_widget = widget
                        start_project_delete_hold(widget)
                        event.accept()
                        return True
            elif event_type == QEvent.Type.MouseMove:
                if self.delete_pointer_captured:
                    if self.active_delete_widget is not None:
                        try:
                            local_pos = self.active_delete_widget.mapFrom(self.list_widget.viewport(), event.position().toPoint())
                            if not self.active_delete_widget.delete_icon_rect().adjusted(-5.0, -5.0, 5.0, 5.0).contains(QPointF(local_pos)):
                                cancel_project_delete_hold(self.active_delete_widget)
                                self.active_delete_widget = None
                        except RuntimeError:
                            self.active_delete_widget = None
                    event.accept()
                    return True
                drag_pressed = getattr(self.list_widget, "sc_drag_pressed", False)
                if drag_pressed and event.buttons() & Qt.MouseButton.LeftButton:
                    press_pos = getattr(self.list_widget, "sc_drag_press_pos", event.globalPosition())
                    delta = event.globalPosition() - press_pos
                    if abs(delta.x()) + abs(delta.y()) >= QApplication.startDragDistance():
                        self.suspend_project_audio_preview_for_drag()
                if not getattr(self.list_widget, "sc_dragging", False):
                    self.update_cover_hover(self.list_widget.itemAt(event.position().toPoint()))
            elif event_type == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                if getattr(self.list_widget, "sc_dragging", False):
                    self.suspend_project_audio_preview_for_drag()
                if self.delete_pointer_captured:
                    if self.active_delete_widget is not None:
                        try:
                            cancel_project_delete_hold(self.active_delete_widget)
                        except RuntimeError:
                            pass
                    self.active_delete_widget = None
                    self.delete_pointer_captured = False
                    event.accept()
                    return True
        return super().eventFilter(watched, event)

    @staticmethod
    def project_folders_from_mime_data(mime_data):
        if mime_data is None or not mime_data.hasUrls():
            return []
        project_paths = []
        seen = set()
        for url in mime_data.urls():
            if not url.isLocalFile():
                continue
            candidate = Path(url.toLocalFile())
            if candidate.is_dir():
                key = StartScreen.normalized_project_path(candidate)
                if key not in seen:
                    seen.add(key)
                    project_paths.append(candidate)
        return project_paths

    def dragEnterEvent(self, event):
        if self.project_folders_from_mime_data(event.mimeData()):
            self.project_preview_external_drag_active = True
            self.suspend_project_audio_preview_for_drag()
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if self.project_folders_from_mime_data(event.mimeData()):
            self.project_preview_external_drag_active = True
            self.suspend_project_audio_preview_for_drag()
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dragLeaveEvent(self, event):
        self.project_preview_external_drag_active = False
        self.suspend_project_audio_preview_for_drag()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        project_paths = self.project_folders_from_mime_data(event.mimeData())
        if not project_paths:
            super().dropEvent(event)
            return
        self.project_preview_external_drag_active = False
        event.acceptProposedAction()
        self.add_dropped_projects(project_paths)

    def add_dropped_projects(self, project_paths):
        if hasattr(self.editor, 'play_ui_sound_suppressed'):
            pan = self.editor.get_pan_for_widget(self.list_widget)
            self.editor.play_ui_sound_suppressed('UI Click', pan)
        dropped = []
        dropped_keys = set()
        for project_path in project_paths:
            if hasattr(self.editor, "resolve_nested_project_folder"):
                project_path = self.editor.resolve_nested_project_folder(project_path)
            key = self.normalized_project_path(project_path)
            if key in dropped_keys:
                continue
            dropped_keys.add(key)
            dropped.append(str(Path(project_path)))
        existing = [
            project_path for project_path in self.editor.recent_projects
            if self.normalized_project_path(project_path) not in dropped_keys
        ]
        self.editor.recent_projects = dropped + existing
        self.editor.save_game_config()
        self.load_projects()
        count = len(dropped)
        message = "Added to Project Select" if count == 1 else f"Added {count} projects to Project Select"
        self.editor.save_toast.show_message(message)

    @staticmethod
    def normalized_project_path(path):
        try:
            return os.path.normcase(str(Path(path).resolve()))
        except OSError:
            return os.path.normcase(os.path.abspath(str(path)))

    def remove_project_from_select(self, project_path):
        project_key = self.normalized_project_path(project_path)
        self.editor.recent_projects = [
            entry for entry in self.editor.recent_projects
            if self.normalized_project_path(entry) != project_key
        ]
        self.editor.save_game_config()
        self.load_projects()
        self.editor.save_toast.show_message("Removed from Project Select")

    def confirm_project_delete(self, path, widget):
        self.update_cover_hover(None)
        self.release_project_audio_preview()
        try:
            reset_project_delete_hold(widget)
        except RuntimeError:
            pass
        self.active_delete_widget = None
        self.delete_pointer_captured = False
        project_path = Path(path)
        choice_dialog = ProjectRemovalChoiceDialog(self, project_path.name)
        if choice_dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if choice_dialog.choice == "remove":
            self.remove_project_from_select(project_path)
            return
        if choice_dialog.choice != "delete":
            return
        dialog = ProjectDeleteConfirmationDialog(self, project_path.name)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            resolved = project_path.resolve(strict=True)
            protected = {Path(resolved.anchor).resolve()}
            for candidate in (getattr(self.editor, 'game_root_path', None), getattr(self.editor, 'game_custom_maps_path', None)):
                if candidate:
                    try:
                        protected.add(Path(candidate).resolve())
                    except OSError:
                        pass
            if not resolved.is_dir() or project_path.is_symlink() or resolved in protected:
                raise OSError("This folder cannot be deleted safely.")
            current_path = getattr(self.editor, 'project_folder', None)
            deleting_current = False
            if current_path:
                try:
                    deleting_current = Path(current_path).resolve() == resolved
                except OSError:
                    deleting_current = False
            if deleting_current:
                if getattr(self.editor, 'is_playing', False):
                    self.editor.toggle_play()
                if hasattr(self.editor, 'video_controller'):
                    self.editor.video_controller.release()
                self.editor.stop_music_playback(release=True)
                self.editor.stop_all_hold_sounds()
            shutil.rmtree(resolved)
            resolved_key = os.path.normcase(str(resolved))
            self.editor.recent_projects = [
                entry for entry in self.editor.recent_projects
                if os.path.normcase(str(Path(entry).resolve())) != resolved_key
            ]
            if deleting_current:
                self.editor.project_folder = None
                self.editor.current_chart = None
                self.editor.beatmaps.clear()
                self.editor.current_audio_filename = None
                self.editor._current_audio_path = None
                self.editor.timeline.beatmap = None
                self.editor.timeline.selected_objects.clear()
                self.editor.lbl_path.setText("No project loaded")
                self.editor.update_window_title()
                self.editor.update_ui_state()
            self.editor.save_game_config()
            self.load_projects()
            self.editor.save_toast.show_message("Beatmap Deleted")
        except (OSError, PermissionError) as error:
            QMessageBox.critical(self, "Delete Beatmap", f"The beatmap could not be deleted:\n{error}")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'lbl_title'):
            self.position_title()
            QTimer.singleShot(0, self.position_title)
        if hasattr(self, 'combo_view') and self.combo_view.currentText() == "Cover View":
            self.cover_resize_timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        pending = getattr(self, "_pending_project_list", None)
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        if pending is not None and not getattr(self.editor, "_startup_splash_active", False):
            self.project_list_loaded(*pending)
        self.cover_cancel_event = threading.Event()
        if self.project_stats_cancel_event.is_set():
            self.project_stats_cancel_event = threading.Event()
        self.project_preview_last_frame = time.perf_counter()
        handle = self.window().windowHandle()
        if handle is not None and handle is not self.cover_screen_connection:
            if self.cover_screen_connection is not None:
                try:
                    self.cover_screen_connection.screenChanged.disconnect(self.cover_screen_changed)
                except (RuntimeError, TypeError):
                    pass
            handle.screenChanged.connect(self.cover_screen_changed)
            self.cover_screen_connection = handle
        self.cover_resize_timer.start(0)
        self.schedule_visible_cover_update()
        self.project_search_bar.update_matches()
        if self.combo_sort.currentText() == "Object Amount":
            self.start_project_note_count_load()

    def cover_screen_changed(self, screen):
        self.cover_grid_dpr = 0.0
        self.cover_resize_timer.start(0)

    def hideEvent(self, event):
        self.project_search_bar.timer.stop()
        self.project_search_bar.clear_hide_timer.stop()
        self.cover_cancel_event.set()
        self.project_stats_cancel_event.set()
        self.project_stats_generation += 1
        self.project_stats_task_generation = -1
        self.project_stats_thread_pool.clear()
        self.project_preview_external_drag_active = False
        self.set_project_audio_preview_hover(None)
        self.release_project_audio_preview()
        self.cover_resize_timer.stop()
        self.visible_cover_timer.stop()
        self.cover_reveal_timer.stop()
        self.project_metadata_timer.stop()
        self.item_move_animator.finish()
        self.active_cover_animations.clear()
        self.pending_cover_animations.clear()
        self.pending_cover_animation_tiles.clear()
        self.cover_enter_sound_counter = 0
        self.visible_cover_tiles.clear()
        self.reveal_cover_tiles.clear()
        self.managed_cover_tiles.clear()
        self.cover_generation += 1
        self.pending_cover_requests.clear()
        self.cover_request_tiles.clear()
        self.cover_load_sequence = 0
        self.cover_commit_sequence = 0
        self.completed_cover_loads.clear()
        self.preloaded_cover_tiles.clear()
        self.cover_thread_pool.clear()
        self.cover_pixmap_cache.clear()
        self.cover_pixmap_cache_bytes = 0
        self.hovered_cover_item = None
        self.active_delete_widget = None
        self.delete_pointer_captured = False
        for widget in self.visible_project_widgets.values():
            if isinstance(widget, ProjectCoverTile):
                widget.release_cover()
            widget.hide()
            widget.deleteLater()
        self.visible_project_widgets.clear()
        self.project_tiles.clear()
        super().hideEvent(event)

    @staticmethod
    def count_project_objects(map_files, cancel_event=None):
        note_count = 0
        for file in map_files:
            if cancel_event is not None and cancel_event.is_set():
                return note_count
            try:
                with open(file, "r", encoding="utf-8") as handle:
                    object_section = None
                    is_centered = False
                    for line in handle:
                        if cancel_event is not None and cancel_event.is_set():
                            return note_count
                        line = line.strip()
                        if line.startswith("[") and line.endswith("]"):
                            object_section = line.strip("[]") if line in ("[HitObjects]", "[Events]") else None
                            continue
                        if object_section and line and not line.startswith("//"):
                            if match_custom_hitobject_line(line, object_section) is not None:
                                note_count += 1
                                continue
                            if object_section != "HitObjects":
                                continue
                            parts = line.split(",")
                            if len(parts) >= 5:
                                try:
                                    x_val = interpreted_hitobject_x(parts[0].strip())
                                except (TypeError, ValueError):
                                    continue
                                if x_val is None:
                                    continue
                                hitsound = parts[4].strip()
                                if x_val == 384 and hitsound == "2":
                                    is_centered = not is_centered
                                elif x_val == 384 and hitsound == "8" and is_centered:
                                    continue
                            note_count += 1
            except (OSError, UnicodeError):
                pass
        return note_count

    def start_project_note_count_load(self):
        missing = [
            (project["cache_key"], project["stats_signature"], project["map_files"])
            for project in self.projects_data
            if project["notes"] is None
        ]
        if not missing:
            return False
        if self.project_stats_cancel_event.is_set():
            self.project_stats_cancel_event = threading.Event()
        if self.project_stats_task_generation != self.project_stats_generation:
            self.project_stats_task_generation = self.project_stats_generation
            self.project_stats_thread_pool.start(ProjectStatsLoadTask(
                self.project_stats_generation,
                missing,
                self.project_stats_signals,
                self.project_stats_cancel_event,
            ))
        return True

    def project_note_counts_loaded(self, generation, results):
        if generation != self.project_stats_generation:
            return
        self.project_stats_task_generation = -1
        by_key = {project["cache_key"]: project for project in self.projects_data}
        for cache_key, signature, count in results:
            project = by_key.get(cache_key)
            if project is None or project["stats_signature"] != signature:
                continue
            project["notes"] = count
            self.project_stats_cache[cache_key] = (signature, count)
        if self.combo_sort.currentText() == "Object Amount":
            self.sort_project_items()

    def sort_projects_data(self):
        sort_mode = self.combo_sort.currentText()
        if sort_mode == "Recent":
            self.projects_data.sort(key=lambda item: item["recent_index"])
        elif sort_mode == "Name":
            self.projects_data.sort(key=lambda item: item["name"].lower())
        elif sort_mode == "Object Amount":
            if all(project["notes"] is not None for project in self.projects_data):
                self.projects_data.sort(key=lambda item: item["notes"], reverse=True)

    def start_list_reveal(self):
        if self.combo_view.currentText() != "List View" or not self.isVisible():
            return
        self.list_widget.doItemsLayout()
        self.update_visible_project_widgets()
        visible_rect = QRectF(self.list_widget.viewport().rect()).adjusted(0, -20, 0, 20)
        moves = []
        first, last = self.visible_project_range()
        for index in range(first, last):
            item = self.list_widget.item(index)
            row = self.project_widget_for_item(item)
            if not isinstance(row, ProjectListRow):
                continue
            target = QRectF(row.geometry())
            if not target.intersects(visible_rect):
                continue
            row.start_reveal()
            moves.append((row, target.translated(0, 12), target))
        self.item_move_animator.start(moves)

    def sort_project_items(self, index=0):
        if not hasattr(self, 'list_widget') or self.list_widget.count() != len(self.projects_data):
            self.populate_list()
            return
        if self.combo_sort.currentText() == "Object Amount" and self.start_project_note_count_load():
            return
        self.item_move_animator.finish()
        self.update_cover_hover(None)
        old_rects = {
            path: QRectF(widget.geometry())
            for path, widget in self.visible_project_widgets.items()
        }
        scroll_value = self.list_widget.verticalScrollBar().value()
        viewport = self.list_widget.viewport()
        self.sort_projects_data()
        first, last = self.visible_project_range()
        for project in self.projects_data[first:last]:
            path = project["path"]
            if path not in old_rects:
                old_rects[path] = QRectF(self.project_widget_rect(self.project_items[path]))
        for target_index, project in enumerate(self.projects_data):
            self.project_items[project["path"]].sort_rank = target_index
        self.list_widget.sortItems()
        cover_view = self.combo_view.currentText() == "Cover View"
        sort_mode = self.combo_sort.currentText()
        for path, widget in self.visible_project_widgets.items():
            project = self.project_data_by_path[path]
            if cover_view:
                object_count = project["notes"] if sort_mode == "Object Amount" else None
                if widget.object_count != object_count:
                    widget.object_count = object_count
                    widget.card_cache = None
                    widget.card_cache_key = None
            else:
                display_text = project["name"]
                if sort_mode == "Object Amount":
                    display_text += f"  ({project['notes']} objects)"
                widget.set_text(display_text)
                widget.finish_reveal()
        self.list_widget.doItemsLayout()
        self.list_widget.verticalScrollBar().setValue(scroll_value)
        self.list_widget.doItemsLayout()
        self.update_visible_project_widgets(keep_existing=True)
        visible_rect = QRectF(viewport.rect()).adjusted(0, -100, 0, 100)
        moves = []
        for path, widget in self.visible_project_widgets.items():
            item = self.project_items[path]
            old_rect = old_rects.get(path, QRectF(widget.geometry()))
            target = QRectF(self.project_widget_rect(item))
            if old_rect.intersects(visible_rect) or target.intersects(visible_rect):
                moves.append((widget, old_rect, target))
        self.item_move_animator.start(moves)
        self.schedule_visible_cover_update()
        self.project_search_bar.update_matches()

    def load_projects(self):
        self.project_list_loading = True
        self.project_stats_cancel_event.set()
        self.project_stats_cancel_event = threading.Event()
        self.project_stats_generation += 1
        if hasattr(self.editor, "clear_project_metadata_preview"):
            self.editor.clear_project_metadata_preview(force=True)
        configured_view = getattr(self.editor, "project_view_mode", "Cover View")
        configured_view = configured_view if configured_view in ("List View", "Cover View") else "Cover View"
        if self.combo_view.currentText() != configured_view:
            self.combo_view.blockSignals(True)
            self.combo_view.setCurrentText(configured_view)
            self.combo_view.blockSignals(False)
        self.project_list_cancel_event.set()
        self.project_list_cancel_event = threading.Event()
        self.project_list_generation += 1
        self.project_list_thread_pool.clear()
        self.project_list_thread_pool.start(ProjectListLoadTask(
            self.project_list_generation,
            list(self.editor.recent_projects),
            getattr(self.editor, "resolve_nested_project_folder", None),
            dict(self.project_stats_cache),
            self.project_list_signals,
            self.project_list_cancel_event,
        ))

    def project_list_loaded(self, generation, projects, resolved_paths):
        if generation != self.project_list_generation:
            return
        if getattr(self.editor, "_startup_splash_active", False):
            self._pending_project_list = (generation, projects, resolved_paths)
            return
        self._pending_project_list = None
        self.projects_data = projects
        if resolved_paths != self.editor.recent_projects:
            self.editor.recent_projects = resolved_paths
            self.editor.save_game_config()
        active_cache_keys = {project["cache_key"] for project in projects}
        self.project_stats_cache = {
            key: value
            for key, value in self.project_stats_cache.items()
            if key in active_cache_keys
        }
        self.project_list_loading = False
        self.populate_list()

    def populate_list(self):
        self.item_move_animator.finish()
        self.update_cover_hover(None)
        for widget in self.visible_project_widgets.values():
            widget.hide()
            widget.deleteLater()
        self.visible_project_widgets.clear()
        self.cover_generation += 1
        self.pending_cover_requests.clear()
        self.cover_request_tiles.clear()
        self.cover_load_sequence = 0
        self.cover_commit_sequence = 0
        self.completed_cover_loads.clear()
        self.preloaded_cover_tiles.clear()
        self.cover_thread_pool.clear()
        self.active_cover_animations.clear()
        self.pending_cover_animations.clear()
        self.pending_cover_animation_tiles.clear()
        self.cover_enter_sound_counter = 0
        self.visible_cover_tiles.clear()
        self.reveal_cover_tiles.clear()
        self.managed_cover_tiles.clear()
        self.revealed_cover_paths.clear()
        self.cover_reveal_timer.stop()
        self.list_widget.clear()
        self.project_tiles = {}
        self.project_items = {}
        self.project_data_by_path = {}
        self.configure_project_view()
        self.sort_projects_data()
        self.project_data_by_path = {project["path"]: project for project in self.projects_data}
        sort_mode = self.combo_sort.currentText()

        cover_view = self.combo_view.currentText() == "Cover View"
        for rank, proj in enumerate(self.projects_data):
            item = ProjectListItem()
            item.sort_rank = rank
            item.setData(Qt.ItemDataRole.UserRole, proj["path"])
            self.project_items[proj["path"]] = item
            if cover_view:
                if self.cover_grid_cell_size > 0:
                    item.setSizeHint(QSize(self.cover_grid_cell_size, self.cover_grid_cell_size))
            else:
                item.setSizeHint(QSize(0, self.project_list_row_height()))
            self.list_widget.addItem(item)
        if cover_view:
            QTimer.singleShot(0, self.update_cover_grid_geometry)
        else:
            QTimer.singleShot(0, self.start_list_reveal)
        if sort_mode == "Object Amount":
            self.start_project_note_count_load()

        self.project_search_bar.update_matches()

    def on_item_click(self, item):
        if self.pending_project_open:
            return
        widget = self.project_widget_for_item(item)
        if widget is not None and hasattr(widget, "delete_icon_rect"):
            local_pos = widget.mapFromGlobal(QCursor.pos())
            if widget.delete_icon_rect().adjusted(-5.0, -5.0, 5.0, 5.0).contains(QPointF(local_pos)):
                return
        path = item.data(Qt.ItemDataRole.UserRole)
        if path:
            if hasattr(self.editor, 'play_ui_sound_suppressed'):
                pan = self.editor.get_pan_for_widget(self.list_widget)
                self.editor.play_ui_sound_suppressed('UI Click', pan)
            if not self.editor.confirm_unsaved_changes("load"):
                return
            tile = widget
            if isinstance(tile, ProjectCoverTile):
                self.pending_project_open = True
                tile.start_open_animation(lambda project_path=Path(path): self.complete_project_open(project_path))
            else:
                self.editor.transition_to_project(Path(path))

    def complete_project_open(self, path):
        try:
            self.editor.transition_to_project(path)
        finally:
            self.pending_project_open = False
