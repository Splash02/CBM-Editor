from .services import *
from .install import *
from .main_window_editor import MainWindowEditorMixin
import math
import random
import uuid
from PyQt6.QtCore import QPoint, QRectF
from PyQt6.QtGui import QKeySequence, QPainter, QPixmap, QShortcut
from PyQt6.QtWidgets import QGraphicsOpacityEffect

register_shared_globals(globals())

RESERVED_SIDEBAR_MEDIA_FILENAMES = frozenset({"bg.png", "ui_bg.png", "icon.png", "icon_pre.png"})

class UpdateFileUnavailableError(RuntimeError):
    pass

class MainWindow(MainWindowEditorMixin, QMainWindow):
    def __init__(self):
        super().__init__()
        self._is_initialized = False
        self.pressed_keys = set()
        QApplication.instance().applicationStateChanged.connect(self.on_application_state_changed)
        self.last_slider_val = {}
        self.last_hotkey_time = {}
        self.last_global_slider_sound_time = 0
        self.global_scale_preference = 1.0
        self.global_scale = 1.0
        self._scale_screen_signal_connected = False
        self._scale_screen = None
        self.update_window_title()
        self.resize(1460, 878)
        self._fullscreen_restore_geometry = None
        self._fullscreen_restore_maximized = False
        self._startup_maximized_requested = False
        self._startup_fullscreen_requested = False
        self.fullscreen_shortcut = QShortcut(QKeySequence("F11"), self)
        self.fullscreen_shortcut.activated.connect(self.toggle_borderless_fullscreen)
        
        self.audio_engine = get_audio_engine()
        self.sounds = {}
        self.toast_enter_sound_variants = []
        self.toast_exit_sound_variants = []
        self.project_cover_enter_sound_variants = []
        self.metronome_sound = None
        self.master_volume = 1.0
        self.music_volume = 1.0
        self.fx_volume = 1.0
        self.ui_volume = 1.0
        self.playback_speed = 1.0
        self.current_background = "None"
        self.current_colors = DEFAULT_COLORS.copy()
        
        self.current_playback_channel = None
        self.event_default_order = "Before"
        self.enable_3d_sound = True
        self.enable_visualizer = True
        self.sidebar_display_mode = "Visualizer"
        self.sidebar_media_filename = ""
        self.enable_beatflash = True
        self.auto_save = False
        self.enable_backups = True
        self.disable_collisions = False
        self.objects_follow_bpm_grid = True
        self.delay_60ms_enabled = True
        self.use_original_audio = False
        self.audio_backend = self.audio_engine.backend_name
        self.side_menu_opacity = 97
        self.update_channel = "Preview" if PREVIEW_VERSION else "Stable"
        self.video_preview_enabled = True
        self.custom_notes_enabled = True
        self.custom_notes = []
        self.custom_note_tombstones = []
        self.enable_rpc = True
        self.file_extension_setting = ".txt"
        self.official_editor_values = False
        self.project_view_mode = "Cover View"
        
        self.auto_save_timer = QTimer(self)
        self.auto_save_timer.timeout.connect(self.do_auto_save)
        self.auto_save_timer.start(10000)

        self.config_save_timer = QTimer(self)
        self.config_save_timer.setSingleShot(True)
        self.config_save_timer.setInterval(300)
        self.config_save_timer.timeout.connect(self.save_game_config)
        
        self.project_folder: Optional[Path] = None
        self.beatmaps: Dict[str, BeatmapData] = {}
        self.current_chart: Optional[BeatmapData] = None
        self.game_custom_maps_path: Optional[Path] = None
        self.game_root_path: Optional[Path] = None
        self.resource_directory = get_chart_editor_resources_directory(create=True)
        
        self.is_playing = False
        self.background_playback_timer = QTimer(self)
        self.background_playback_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.background_playback_timer.setInterval(max(1, int(1000 / TARGET_FPS)))
        self.background_playback_timer.timeout.connect(self.tick_background_playback)
        self.fullscreen_idle_present_timer = QTimer(self)
        self.fullscreen_idle_present_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.fullscreen_idle_present_timer.timeout.connect(self.present_fullscreen_idle_frame)
        self.next_note_index = 0
        self._next_visualizer_submit = 0.0
        self.last_visualizer_level_update = time.perf_counter()
        
        self.audio_start_ms = 0.0
        self.system_start_tick = 0
        self._audio_waiting_for_zero = False
        self.last_played_notes = set()
        self.active_tails = []
        
        self.recent_projects = []
        
        self.metronome_active = False
        self._metronome_schedule_end_ms = None
        self._metronome_timing = None
        self._metronome_voices = []
        self.last_beat_flash_index = -1
        
        self.visualizer_level = 0.0
        self.audio_analysis_worker = None
        self.audio_analysis_workers = []
        self._audio_analysis_key = None
        self._audio_analysis_completed_key = None
        self.audio_import_worker = None
        self.audio_import_dialog = None
        self.audio_import_context = None
        self.project_audio_filename = ""
        self.project_beatmap_filenames = set()
        self.video_job_worker = None
        self.video_progress_dialog = None
        self.video_configuration_window = None
        self.auto_save_worker = None
        self._save_queue = []
        self._save_snapshot_job = None
        self._save_wait_loop = None
        self._save_failures = 0
        self._project_export_active = False
        self._project_export_host = None
        self._project_export_worker = None
        self._project_export_pending = None
        self._project_export_progress = None
        QApplication.instance().aboutToQuit.connect(self.stop_project_export)
        self.save_io_lock = threading.Lock()
        
        self.setup_ui()
        self.project_select_presenter = ProjectSelectPresenter(self.project_select_backdrop)
        self.project_select_presenter.frameSwapped.connect(self.project_select_frame_swapped)
        self._project_select_pointer_deadline = 0.0
        self.project_select_frame_timer = QTimer(self)
        self.project_select_frame_timer.setTimerType(Qt.TimerType.PreciseTimer)
        frame_interval = max(1, int(round(1000 / max(60, TARGET_FPS))))
        self._project_select_frame_interval = frame_interval
        self.project_select_frame_timer.setInterval(frame_interval)
        self.project_select_frame_timer.timeout.connect(self.advance_project_select_frame)
        self._view_transition_active = False
        self._view_transition_phase = ""
        self._view_transition_elapsed = 0.0
        self._view_transition_last_tick = 0.0
        self._view_transition_targets = []
        self._view_transition_action = None
        self._view_transition_curtain = ViewTransitionCurtain(self.centralWidget())
        self._view_transition_timer = QTimer(self)
        self._view_transition_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._view_transition_timer.setInterval(frame_interval)
        self._view_transition_timer.timeout.connect(self.advance_view_transition)
        self._project_transition_loading = False
        self._project_transition_pending = False
        self.save_toast = SaveToast(self)
        self.video_controller = VideoPreviewController(self)
        self.video_controller.transition_ready.connect(self.finish_pending_project_transition)
        self._project_video_visible = False
        self.start_screen.setVisible(True)
        self.ensure_game_path() 
        self.start_screen.load_projects()
        self.timeline.hide()
        self.sidebar_vis.hide()
        self.project_select_presenter.show()
        self.update_ui_state()
        
        self.current_audio_filename = None
        self._current_audio_path = None
        self._playback_audio_key = None
        
        self.rpc_timer = QTimer()

        self.rpc_timer.setInterval(15000)
        self.rpc_timer.timeout.connect(self.update_discord_presence)
        if self.enable_rpc:
            self.rpc_timer.start()
        
        self.app_start_time = time.time()
        self.rpc = None
        self.rpc_worker = None

        self.setStyleSheet(get_scaled_stylesheet(BASE_WINDOW_STYLESHEET, self.global_scale, self.ui_brightness))
        self._update_checks_disabled_for_session = False
        self._manual_update_check_available_at = 0.0
        self._update_last_checked_at = 0.0
        self.update_check_timer = QTimer(self)
        self.update_check_timer.setInterval(10 * 60 * 1000)
        self.update_check_timer.timeout.connect(self.check_updates)
        if not MICROSOFT_STORE_BUILD:
            self.update_check_timer.start()
            self.check_updates()
        
        self.vis_worker = None
        self.update_visualizer_worker_state()
        
        QTimer.singleShot(100, self.init_discord_rpc)
        self._is_initialized = True

    def toggle_borderless_fullscreen(self):
        for combo in self.findChildren(QComboBox):
            popup = getattr(combo, "_popup", None)
            if popup is not None and popup.isVisible():
                popup.hide()
        if self.isFullScreen():
            restore_geometry = self._fullscreen_restore_geometry
            restore_maximized = self._fullscreen_restore_maximized
            self.showNormal()
            if restore_maximized:
                self.showMaximized()
            elif restore_geometry is not None:
                self.restoreGeometry(restore_geometry)
            return
        self._fullscreen_restore_geometry = self.saveGeometry()
        self._fullscreen_restore_maximized = self.isMaximized()
        self.showFullScreen()

    def apply_startup_fullscreen(self):
        fullscreen_requested = self._startup_fullscreen_requested
        maximized_requested = self._startup_maximized_requested
        self._startup_fullscreen_requested = False
        self._startup_maximized_requested = False
        if fullscreen_requested:
            if maximized_requested:
                self.showMaximized()
                QTimer.singleShot(0, self.enter_startup_fullscreen)
            else:
                self.enter_startup_fullscreen()
            return
        if maximized_requested:
            self.showMaximized()
            QTimer.singleShot(0, self.finish_startup_fullscreen)

    def enter_startup_fullscreen(self):
        if self.isFullScreen():
            return
        self._fullscreen_restore_geometry = self.saveGeometry()
        self._fullscreen_restore_maximized = self.isMaximized()
        self.showFullScreen()
        QTimer.singleShot(0, self.finish_startup_fullscreen)

    def finish_startup_fullscreen(self):
        window_handle = self.windowHandle()
        screen = window_handle.screen() if window_handle is not None else QApplication.primaryScreen()
        self.apply_automatic_global_scale(screen)
        self.apply_global_scale_geometry()
        if self.centralWidget() is not None:
            self.centralWidget().updateGeometry()
            self.centralWidget().update()
        self.raise_()
        self.activateWindow()
        self.update()

    def resizeEvent(self, event):
        if getattr(self, '_is_initialized', False):
            self.config_save_timer.start()
        if hasattr(self, 'sidebar_vis'):
            self.sidebar_vis.set_visible_based_on_height(self.height() / max(0.1, self.global_scale))
        super().resizeEvent(event)
        self.position_flyout()
        if hasattr(self, '_view_transition_curtain') and self._view_transition_active:
            self._view_transition_curtain.setGeometry(self.centralWidget().rect())

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self.update_project_select_rendering)
        window_handle = self.windowHandle()
        if window_handle is None:
            return
        if not self._scale_screen_signal_connected:
            window_handle.screenChanged.connect(self.on_scale_screen_changed)
            self._scale_screen_signal_connected = True
        self.on_scale_screen_changed(window_handle.screen())

    def on_scale_screen_changed(self, screen):
        if self._scale_screen is not screen:
            if self._scale_screen is not None:
                try:
                    self._scale_screen.availableGeometryChanged.disconnect(self.on_scale_screen_geometry_changed)
                    self._scale_screen.refreshRateChanged.disconnect(self.update_frame_refresh_rate)
                except (RuntimeError, TypeError):
                    pass
            self._scale_screen = screen
            if screen is not None:
                screen.availableGeometryChanged.connect(self.on_scale_screen_geometry_changed)
                screen.refreshRateChanged.connect(self.update_frame_refresh_rate)
        self.apply_automatic_global_scale(screen)
        self.update_frame_refresh_rate()

    def update_frame_refresh_rate(self, *args):
        window_handle = self.windowHandle()
        screen = window_handle.screen() if window_handle is not None else QApplication.primaryScreen()
        refresh_rate = screen.refreshRate() if screen is not None else 60.0
        if not math.isfinite(refresh_rate) or refresh_rate <= 0:
            refresh_rate = 60.0
        set_target_fps(max(1, int(round(refresh_rate))))
        interval = max(1, int(round(1000.0 / refresh_rate)))
        if hasattr(self, 'timeline'):
            self.timeline.set_frame_refresh_rate(refresh_rate)
        if hasattr(self, 'background_playback_timer'):
            self.background_playback_timer.setInterval(interval)
        if hasattr(self, 'project_select_frame_timer'):
            self._project_select_frame_interval = interval
            self.update_project_select_frame_interval()
        if hasattr(self, '_view_transition_timer'):
            self._view_transition_timer.setInterval(interval)
        self.update_fullscreen_idle_present_timer()

    def on_scale_screen_geometry_changed(self, *args):
        self.apply_automatic_global_scale(self._scale_screen)

    def apply_automatic_global_scale(self, screen=None):
        if screen is None:
            window_handle = self.windowHandle()
            screen = window_handle.screen() if window_handle is not None else QApplication.primaryScreen()
        new_scale = automatic_global_scale(screen, self.global_scale_preference)
        if abs(new_scale - self.global_scale) <= 0.001:
            return False
        self.global_scale = new_scale
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(get_scaled_stylesheet(BASE_APP_STYLESHEET, self.global_scale, self.ui_brightness))
        self.setStyleSheet(get_scaled_stylesheet(BASE_WINDOW_STYLESHEET, self.global_scale, self.ui_brightness))
        self.apply_global_scale_geometry()
        if hasattr(self, "resources_window") and self.resources_window:
            self.resources_window.sync_display_style()
        dialog = getattr(self, 'settings_dialog', None)
        if dialog is not None:
            dialog.sync_display_style()
        self.position_flyout()
        return True

    def apply_ui_brightness(self, value):
        if self.ui_brightness == value:
            return
        self.ui_brightness = value
        QApplication.instance().setStyleSheet(get_scaled_stylesheet(BASE_APP_STYLESHEET, self.global_scale, value))
        self.setStyleSheet(get_scaled_stylesheet(BASE_WINDOW_STYLESHEET, self.global_scale, value))
        dialog = getattr(self, 'settings_dialog', None)
        if dialog is not None:
            dialog.setStyleSheet(self.styleSheet())
            dialog.sync_display_style()
            for button in dialog.findChildren(ColorPickerButton):
                button.update_appearance()
        if self.resources_window is not None:
            self.resources_window.sync_display_style()
        if self.video_configuration_window is not None:
            self.video_configuration_window.setStyleSheet(self.styleSheet())
        self.start_screen.update_theme()
        self.update_ui_state()
        self.update_timing_list_style()
        self.btn_tab_meta.update()
        self.btn_tab_timing.update()
        self.timeline.side_panel.update_style()
        self.sidebar_vis.update()
        self.invalidate_ui_background()

    def apply_global_scale_geometry(self):
        scale = max(0.5, min(1.5, float(self.global_scale)))
        px = lambda value, minimum=0: max(minimum, int(round(value * scale)))
        self.setMinimumSize(px(1400, 700), px(820, 410))
        if hasattr(self, 'main_layout'):
            self.main_layout.setContentsMargins(px(11), px(11), px(11), px(11))
            self.main_layout.setSpacing(px(7, 2))
        if hasattr(self, 'left_layout'):
            self.left_layout.setContentsMargins(px(9), px(9), px(9), px(9))
            self.left_layout.setSpacing(px(6, 2))
        if hasattr(self, 'tab_buttons_layout'):
            self.tab_buttons_layout.setContentsMargins(px(12), px(8), px(12), px(2))
        if hasattr(self, 'tab_stack_layout'):
            self.tab_stack_layout.setSpacing(0)
        if hasattr(self, 'btn_tab_meta'):
            self.btn_tab_meta.setMinimumHeight(px(42, 28))
            self.btn_tab_timing.setMinimumHeight(px(42, 28))
        if hasattr(self, 'project_layout'):
            self.project_layout.setContentsMargins(px(10), px(5), px(10), px(10))
            self.project_layout.setSpacing(px(6, 2))
        if hasattr(self, 'form_meta'):
            self.form_meta.setContentsMargins(px(10), px(5), px(10), px(10))
            self.form_meta.setHorizontalSpacing(px(6, 2))
            self.form_meta.setVerticalSpacing(px(6, 2))
        if hasattr(self, 'timing_layout'):
            self.timing_layout.setContentsMargins(px(10), px(5), px(10), px(10))
            self.timing_layout.setSpacing(px(6, 2))
        if hasattr(self, 'right_layout'):
            self.right_layout.setContentsMargins(px(9), px(9), px(9), px(9))
            self.right_layout.setSpacing(px(6, 2))
        if hasattr(self, 'toolbar_layout'):
            self.toolbar_layout.setSpacing(px(6, 2))
        if hasattr(self, 'play_toolbar_spacer'):
            self.play_toolbar_spacer.changeSize(px(20), 0, QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)
        if hasattr(self, 'btn_play'):
            self.btn_play.setFixedWidth(px(160, 80))
        if hasattr(self, 'timeline_time_label'):
            self.timeline_time_label.setMinimumHeight(px(16, 8))
        if hasattr(self, 'combo_note_style'):
            self.combo_note_style.setMinimumWidth(px(90, 44))
        if hasattr(self, 'combo_brawl_cop'):
            self.combo_brawl_cop.setMinimumWidth(px(90, 44))
        if hasattr(self, 'combo_speed'):
            self.combo_speed.setMinimumWidth(px(70, 34))
        if hasattr(self, 'spin_grid'):
            self.spin_grid.setFixedWidth(px(60, 30))
        if hasattr(self, 'timeline_scrollbar'):
            self.timeline_scrollbar.set_ui_scale(scale)
        if hasattr(self, 'timeline'):
            self.timeline.setMinimumHeight(px(400, 200))
            self.timeline.update()
        for name in ('audio_label', 'cover_label', 'video_label'):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.setFixedHeight(px(40, 20))
        for layout in getattr(self, '_compact_scale_layouts', ()):
            layout.setSpacing(px(2, 1))
        for button in getattr(self, '_toolbar_buttons', ()):
            button.setMinimumWidth(1)
        compact_height = px(32, 16)
        toolbar_height = px(40, 20)
        for control in getattr(self, '_sidebar_scale_controls', ()):
            control.setFixedHeight(compact_height)
        if hasattr(self, 'bpm_row_widget'):
            self.bpm_row_widget.setFixedHeight(compact_height)
        if hasattr(self, 'btn_bpm_match'):
            self.meta_widgets['BPM'].setFixedHeight(compact_height)
            self.btn_bpm_match.setFixedHeight(compact_height)
            self.btn_bpm_match.setStyleSheet(scale_stylesheet_dimensions(
                "QPushButton#MatchButton { min-height: 0px; padding: 0px 5px; } "
                "QPushButton#MatchButton:pressed { padding-top: 3px; }",
                scale,
            ))
        for control in getattr(self, '_toolbar_scale_controls', ()):
            control.setFixedHeight(toolbar_height)
        if hasattr(self, 'timeline_time_label'):
            self.timeline_time_label.setFixedHeight(toolbar_height)
        for widget in getattr(self, '_inline_scale_widgets', ()):
            base_style = widget.property("baseScaleStyle")
            if base_style is None:
                base_style = widget.styleSheet()
                widget.setProperty("baseScaleStyle", base_style)
            widget.setStyleSheet(scale_stylesheet_dimensions(base_style, scale))
        self.update_difficulty_name_style()
        if hasattr(self, 'timing_readout'):
            self.timing_readout.set_scale(scale)
        self.update_timing_list_style()
        if hasattr(self, 'start_screen'):
            self.start_screen.apply_ui_scale()
        if hasattr(self, 'save_toast'):
            self.save_toast.update_scale()
        update_shadow_scale(self, scale)
        if hasattr(self, 'sidebar_vis'):
            self.sidebar_vis.set_visible_based_on_height(self.height() / scale)
        if self.centralWidget() is not None:
            self.centralWidget().layout().invalidate()
            self.centralWidget().updateGeometry()
        for control in getattr(self, '_sidebar_scale_controls', ()) + getattr(self, '_toolbar_scale_controls', ()):
            control.style().unpolish(control)
            control.style().polish(control)
            control.updateGeometry()
        QTimer.singleShot(0, self.update_sidebar_stack_height)
        if hasattr(self, 'update_custom_note_button_visibility'):
            QTimer.singleShot(0, self.update_custom_note_button_visibility)
        if hasattr(self, 'timeline') and hasattr(self.timeline, 'side_panel'):
            self.timeline.side_panel.update_style()
            QTimer.singleShot(0, self.timeline.side_panel.reposition)
        self.position_flyout()

    def update_sidebar_stack_height(self):
        stack = getattr(self, 'stack_meta_timing', None)
        if stack is None:
            return
        if stack.currentWidget() is getattr(self, 'gb_meta', None):
            stack.setMinimumHeight(0)
            stack.setMaximumHeight(16777215)
            self.gb_meta.layout().activate()
            stack.setFixedHeight(max(1, self.gb_meta.sizeHint().height()))
        else:
            stack.setMinimumHeight(0)
            stack.setMaximumHeight(16777215)
            stack.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.left_layout.invalidate()
        QTimer.singleShot(0, self.raise_sidebar_tabs)

    def on_meta_timing_tab_changed(self, index):
        self._meta_timing_reveal_timer.stop()
        clear_panel_reveal(self.gb_meta)
        clear_panel_reveal(self.gb_timing)
        self._meta_timing_reveal_timer.start(0)

    def reveal_meta_timing_tab(self):
        self.update_sidebar_stack_height()
        if getattr(self, 'start_screen', None) and self.start_screen.isVisible():
            return
        panel = self.stack_meta_timing.currentWidget()
        if panel is None or not panel.isVisible():
            return
        extra_widgets = (self.timing_readout, self.list_bpm) if panel is self.gb_timing else ()
        prepare_panel_reveal(panel, extra_widgets=extra_widgets, stagger_total=0.24, row_step=0.24)
        animate_panel_reveal(panel, duration=0.16)

    def raise_sidebar_tabs(self):
        if hasattr(self, 'btn_tab_meta'):
            self.btn_tab_meta.raise_()
            self.btn_tab_timing.raise_()
            self.stack_meta_timing.raise_()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, 'background_playback_timer'):
            self.update_background_playback_timer()
            self.update_fullscreen_idle_present_timer()
            self.update_project_select_rendering()
            if hasattr(self, 'timeline'):
                if self.isMinimized():
                    self.timeline.stop_frame_updates()
                elif event.oldState() & Qt.WindowState.WindowMinimized:
                    self.timeline.update()
                    self.sidebar_vis.update()

    def update_fullscreen_idle_present_timer(self):
        if not hasattr(self, 'fullscreen_idle_present_timer'):
            return
        start_screen = getattr(self, 'start_screen', None)
        if start_screen is not None and start_screen.isVisible():
            self.fullscreen_idle_present_timer.stop()
            return
        timeline = getattr(self, 'timeline', None)
        if timeline is not None and timeline.isVisible() and getattr(timeline, '_frame_updates_active', False):
            self.fullscreen_idle_present_timer.stop()
            return
        if not self.isFullScreen() or self.isMinimized() or self.is_playing or QApplication.applicationState() != Qt.ApplicationState.ApplicationActive:
            self.fullscreen_idle_present_timer.stop()
            return
        window_handle = self.windowHandle()
        screen = window_handle.screen() if window_handle is not None else QApplication.primaryScreen()
        refresh_rate = screen.refreshRate() if screen is not None else 60.0
        self.fullscreen_idle_present_timer.setInterval(max(1, int(1000.0 / max(1.0, refresh_rate))))
        if not self.fullscreen_idle_present_timer.isActive():
            self.fullscreen_idle_present_timer.start()

    def update_project_select_rendering(self):
        if not hasattr(self, "project_select_frame_timer"):
            return
        project_select_visible = not self.start_screen.isHidden()
        self.timeline.setVisible(not project_select_visible)
        self.sidebar_vis.setVisible(
            not project_select_visible
            and self.sidebar_vis_viewport.display_mode == "Visualizer"
        )
        project_select_active = project_select_visible and self.isVisible() and not self.isMinimized()
        self.project_select_presenter.setVisible(project_select_active)
        self.update_project_select_frame_interval()
        if project_select_active:
            if not self.project_select_frame_timer.isActive():
                self.project_select_frame_timer.start()
        else:
            self.project_select_frame_timer.stop()
        self.update_fullscreen_idle_present_timer()

    def update_project_select_frame_interval(self):
        interval = self._project_select_frame_interval
        if self.project_select_presenter.isVisible() and self.project_select_presenter.isValid():
            interval = 2 * interval + 1
        if self.project_select_frame_timer.interval() != interval:
            self.project_select_frame_timer.setInterval(interval)

    def project_select_frame_swapped(self):
        if (
            self.project_select_presenter.isVisible() and self.project_select_presenter.isValid()
            and self.project_select_frame_timer.isActive()
        ):
            self.project_select_frame_timer.start(2 * self._project_select_frame_interval + 1)
            self.advance_project_select_frame()

    def advance_project_select_frame(self):
        project_list = self.start_screen.list_widget
        scrollbar = project_list.verticalScrollBar()
        scroll_position = scrollbar.value()
        self.timeline.perform_frame_update()
        presenter = self.project_select_presenter
        if (
            presenter.isVisible() and presenter.isValid()
            and scrollbar.value() == scroll_position
            and (project_list.is_scrolling() or time.perf_counter() < self._project_select_pointer_deadline)
        ):
            presenter.update()

    def present_fullscreen_idle_frame(self):
        if not self.is_playing and self.isVisible():
            self.update(0, 0, 1, 1)

    def update_background_playback_timer(self):
        should_run = self.isMinimized() and self.is_playing
        if should_run:
            if not self.background_playback_timer.isActive():
                self.background_playback_timer.start()
        elif self.background_playback_timer.isActive():
            self.background_playback_timer.stop()

    def tick_background_playback(self):
        if not self.isMinimized() or not self.is_playing:
            self.background_playback_timer.stop()
            return
        self.tick(background=True)
        if not self.is_playing:
            self.background_playback_timer.stop()

    def clear_pressed_input_state(self):
        self.pressed_keys.clear()
        if hasattr(self, 'undo_redo_timer') and self.undo_redo_timer.isActive():
            self.undo_redo_timer.stop()
        timeline = getattr(self, 'timeline', None)
        if timeline:
            timeline.pressed_keys.clear()
            timeline.range_select_anchor = None
            timeline.is_g_pressed = False
            timeline.edge_scroll_speed = 0

    def on_application_state_changed(self, state):
        if state != Qt.ApplicationState.ApplicationActive:
            self.clear_pressed_input_state()
            self._project_select_pointer_deadline = 0.0
        self.update_fullscreen_idle_present_timer()
    
    def confirm_unsaved_changes(self, method="close"):
        if self._save_wait_loop is not None:
            return False
        has_unsaved = False
        for bm in self.beatmaps.values():
            if bm.created and bm.unsaved:
                has_unsaved = True
                break
        
        if not has_unsaved:
            return self.wait_for_pending_saves()
        
        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Icon.Warning)
        msg.setWindowTitle("Unsaved Changes")

        if method == "load":
            msg.setText("Load project without saving?")
            msg.setInformativeText("Do you want to save current changes before loading?")
            btn_save = QPushButton("Save All && Load")
            btn_discard = QPushButton("Load Without Saving")
        elif method == "update":
            msg.setText("You have unsaved changes.")
            msg.setInformativeText("Do you want to save before updating?")
            btn_save = QPushButton("Save")
            btn_discard = QPushButton("Don't Save")
            msg.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)
        else:
            msg.setText("You have unsaved changes.")
            msg.setInformativeText("Do you want to save before closing?")
            btn_save = QPushButton("Save All && Close")
            btn_discard = QPushButton("Close Without Saving")

        msg.addButton(btn_save, QMessageBox.ButtonRole.AcceptRole)
        msg.addButton(btn_discard, QMessageBox.ButtonRole.DestructiveRole)
        btn_cancel = None
        if method != "update":
            btn_cancel = QPushButton("Cancel")
            msg.addButton(btn_cancel, QMessageBox.ButtonRole.RejectRole)
        msg.setDefaultButton(btn_save)
        apply_shadows_to_container(msg)
        msg.exec()
        clicked = msg.clickedButton()

        if btn_cancel is not None and clicked == btn_cancel:
            return False
        if clicked == btn_save:
            charts = []
            for bm in self.beatmaps.values():
                if bm.created and bm.unsaved:
                    charts.append(bm)
                    self.queue_beatmap_save(bm, manual=True)
            return self.wait_for_pending_saves() and all(not chart.unsaved for chart in charts)
        return self.wait_for_pending_saves()

    def closeEvent(self, event):
        if getattr(self, '_project_export_active', False) or self._save_wait_loop is not None:
            event.ignore()
            return
        if not getattr(self, "_update_shutdown_approved", False) and not self.confirm_unsaved_changes("close"):
            event.ignore()
            return

        if not self.wait_for_pending_saves():
            event.ignore()
            return
        self.close_flyout(immediate=True)
        dialog = getattr(self, 'settings_dialog', None)
        if dialog is not None and dialog.blur_worker.isRunning():
            dialog.blur_worker.stop()

        pending = getattr(self, "_pending_update", None)
        if pending and pending.get("ready") and not pending.get("helper_launched"):
            explicit_restart = bool(getattr(self, "_update_shutdown_approved", False))
            try:
                self.launch_update_helper(pending)
                pending["helper_launched"] = True
            except Exception as error:
                self._update_shutdown_approved = False
                if isinstance(error, (UpdateFileUnavailableError, FileNotFoundError, PermissionError)):
                    self.show_update_blocked(error)
                else:
                    version = pending.get("version")
                    channel = pending.get("channel")
                    self.discard_pending_update(close_toast=False)
                    self.show_update_error(error, version, channel)
                if explicit_restart:
                    event.ignore()
                    return
        
        self.save_game_config()
        temp_path = self.resource_directory / "temp"
        if temp_path.exists():
            try:
                shutil.rmtree(temp_path)
            except:
                pass
        if self.vis_worker:
            self.vis_worker.stop()
        for worker in list(getattr(self, "_changelog_workers", ())):
            if worker.isRunning():
                worker.wait()
        for worker in list(self.audio_analysis_workers):
            if worker.isRunning():
                worker.requestInterruption()
                worker.wait()
        if self.audio_import_worker and self.audio_import_worker.isRunning():
            self.audio_import_worker.requestInterruption()
            self.audio_import_worker.wait()
        if self.video_job_worker and self.video_job_worker.isRunning():
            self.video_job_worker.cancel()
            self.video_job_worker.wait()
        if self.video_configuration_window:
            worker = getattr(self.video_configuration_window, "worker", None)
            if worker and worker.isRunning():
                worker.cancel()
                worker.wait()
        if hasattr(self, "video_controller"):
            self.video_controller.release()
        if self.rpc_worker:
            self.rpc_worker.stop()
        for worker in self.findChildren(QThread):
            if worker.isRunning():
                worker.requestInterruption()
                worker.wait()
        self.stop_music_playback(release=True)
        if self.is_playing:
            gc.enable()
        self.stop_all_hold_sounds()
        for sound in list(self.sounds.values()):
            sound.free()
        self.sounds.clear()
        if self.metronome_sound:
            self.metronome_sound.free()
            self.metronome_sound = None
        super().closeEvent(event)
        
    def update_difficulty_name_style(self):
        if hasattr(self, 'txt_star_name'):
            self.txt_star_name.setStyleSheet(scale_stylesheet_dimensions(
                f"border-bottom: 3px solid {ACCENT_COLOR};",
                getattr(self, 'global_scale', 1.0),
            ))

    def update_ui_group_styles(self):
        style = scale_stylesheet_dimensions("QGroupBox { margin-top: 0px; border: none; background: transparent; }", self.global_scale)
        if hasattr(self, 'gb_proj'): self.gb_proj.setStyleSheet(style)
        if hasattr(self, 'gb_meta'): self.gb_meta.setStyleSheet(style)
        if hasattr(self, 'gb_timing'): self.gb_timing.setStyleSheet(style)
        self.update_difficulty_name_style()
        if hasattr(self, 'resources_window') and self.resources_window:
            self.resources_window.sync_display_style()
        if hasattr(self, 'start_screen') and self.start_screen:
            self.start_screen.update_theme()
        self.update_timing_list_style()

    def update_timing_list_style(self):
        if not hasattr(self, 'list_bpm'):
            return
        light = getattr(self, 'ui_brightness', 60) > 180
        item_color = "rgba(0, 0, 0, 7)" if light else "rgba(255, 255, 255, 7)"
        hover_color = "rgba(0, 0, 0, 18)" if light else "rgba(255, 255, 255, 18)"
        selected_color = "rgba(0, 0, 0, 30)" if light else "rgba(255, 255, 255, 30)"
        text_color = "#171717" if light else "white"
        item_height = max(30, int(round(42 * getattr(self, 'global_scale', 1.0))))
        for index in range(self.list_bpm.count()):
            self.list_bpm.item(index).setSizeHint(QSize(1, item_height))
        self.list_bpm.verticalScrollBar().setProperty("transparentTrack", False)
        self.list_bpm.setStyleSheet(scale_stylesheet_dimensions(f"""
            QListWidget {{
                background-color: rgba(0, 0, 0, 18);
                border: 1px solid #555555;
                border-radius: 12px;
                padding: 5px;
            }}
            QListWidget::viewport {{
                background-color: transparent;
                border-radius: 10px;
            }}
            QListWidget::item {{
                background-color: {item_color};
                color: {text_color};
                border: none;
                border-radius: 8px;
                margin: 2px 1px;
                padding-left: 10px;
            }}
            QListWidget::item:hover {{
                background-color: {hover_color};
                color: {text_color};
            }}
            QListWidget::item:selected {{
                background-color: {selected_color};
                color: {text_color};
            }}
            QListWidget::item:selected:hover {{
                background-color: {selected_color};
                color: {text_color};
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: 8px;
                border: none;
                margin: 0px;
                border-radius: 4px;
            }}
            QScrollBar::handle:vertical {{
                background-color: {UI_THEME['accent']};
                min-height: 20px;
                border-radius: 3px;
                border: none;
                margin: 1px;
            }}
            QScrollBar::handle:vertical:hover {{
                background-color: {UI_THEME['accent_hover']};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
                background: transparent;
                border: none;
            }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
                background: transparent;
                border: none;
            }}
        """, getattr(self, 'global_scale', 1.0)))

    def load_ui_background_image(self):
        try:
            self.release_ui_background_image()
            if getattr(self, 'ui_bg_opacity', 0) <= 0:
                return
            ui_bg_path = self.resource_directory / "ui_bg.png"
            if not ui_bg_path.exists():
                bg_path = self.resource_directory / "bg.png"
                if bg_path.exists():
                    shutil.copy2(str(bg_path), str(ui_bg_path))
            if ui_bg_path.exists():
                self.ui_bg_source_path = str(ui_bg_path)
        except Exception as e:
            print(f"LOAD UI BG ERROR: {e}")
            import traceback
            traceback.print_exc()

    def release_ui_background_image(self):
        self.ui_bg_source_path = None
        self._cached_main_bg = None
        self._cached_main_bg_size = None
        self._cached_main_bg_path = None
        self.invalidate_ui_background()

    def invalidate_ui_background(self):
        self._cached_main_surface = None
        self._cached_main_surface_signature = None
        if hasattr(self, "sidebar_vis"):
            self.sidebar_vis.invalidate_background_cache()
            self.sidebar_vis.update()
        if hasattr(self, "timing_readout"):
            self.timing_readout.invalidate_background_cache()
        self.update()

    def ensure_ui_background_surface(self):
        ui_bg_opacity = max(0, min(100, int(getattr(self, 'ui_bg_opacity', 0))))
        source_path = getattr(self, 'ui_bg_source_path', None)
        if not ui_bg_opacity or not source_path:
            return None
        dpr = max(1.0, float(self.devicePixelRatioF()))
        scaled_size = (
            max(1, int(round(self.width() * dpr))),
            max(1, int(round(self.height() * dpr))),
        )
        background_value = get_ui_background_brightness(getattr(self, 'ui_brightness', 60))
        surface_signature = (
            scaled_size,
            round(dpr, 3),
            background_value,
            ui_bg_opacity,
            source_path,
        )
        if (
            getattr(self, '_cached_main_surface_signature', None) == surface_signature
            and getattr(self, '_cached_main_surface', None) is not None
        ):
            return self._cached_main_surface

        if (
            getattr(self, '_cached_main_bg_size', None) != scaled_size
            or getattr(self, '_cached_main_bg_path', None) != source_path
        ):
            self._cached_main_bg_size = scaled_size
            self._cached_main_bg_path = source_path
            self._cached_main_bg = load_scaled_display_pixmap(
                source_path,
                self,
                self.width(),
                self.height(),
            )

        surface = QPixmap(scaled_size[0], scaled_size[1])
        surface.setDevicePixelRatio(dpr)
        surface.fill(QColor(background_value, background_value, background_value))
        if self._cached_main_bg:
            surface_painter = QPainter(surface)
            surface_painter.setOpacity(ui_bg_opacity / 100.0)
            pixmap_dpr = self._cached_main_bg.devicePixelRatio()
            x = (self.width() - self._cached_main_bg.width() / pixmap_dpr) / 2.0
            y = (self.height() - self._cached_main_bg.height() / pixmap_dpr) / 2.0
            surface_painter.drawPixmap(QPointF(x, y), self._cached_main_bg)
            surface_painter.end()

        self._cached_main_surface = surface
        self._cached_main_surface_signature = surface_signature
        if hasattr(self, "timing_readout"):
            self.timing_readout.invalidate_background_cache()
        return surface

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        background = self.ensure_ui_background_surface()
        if background is not None:
            p.drawPixmap(QPointF(), background)
        else:
            value = get_ui_background_brightness(getattr(self, 'ui_brightness', 60))
            p.fillRect(e.rect(), QColor(value, value, value))
        p.end()

    def get_appdata_dir(self):
        return get_editor_data_directory(create=True)

    def init_discord_rpc(self):
        if not self.enable_rpc:
            return
        if self.rpc_worker and self.rpc_worker.isRunning():
            return
        self.rpc_worker = DiscordRPCWorker("1466206307085455579", self)
        self.rpc_worker.connected.connect(self.on_discord_rpc_connected)
        self.rpc_worker.start()

    def update_rpc_state(self):
        if self.enable_rpc:
            if not self.rpc_timer.isActive():
                self.rpc_timer.start()
            self.init_discord_rpc()
            return
        self.rpc_timer.stop()
        if self.rpc_worker:
            worker = self.rpc_worker
            self.rpc_worker = None
            worker.finished.connect(worker.deleteLater)
            if worker.isFinished():
                worker.deleteLater()
            else:
                worker.stop()
        self.rpc = False

    def on_discord_rpc_connected(self):
        if self.rpc_worker is None or self.sender() is not self.rpc_worker:
            return
        self.rpc = True
        self.update_discord_presence()

    def update_discord_presence(self):
        if not self.rpc_worker or not self.rpc:
            return
        if not self.enable_rpc:
            self.rpc_worker.set_presence(None)
            return
        
        try:
            details = "Idle"
            state = None
            if hasattr(self, 'timeline') and self.timeline and self.timeline.beatmap:
                t = self.timeline.beatmap.metadata.Title
                if not t: t = "Untitled"
                details = f"Working on {t}"
                
                v = self.timeline.beatmap.metadata.Version
                if not v: v = "Normal"
                
                obj_count = 0
                if self.timeline.beatmap.hit_objects:
                    obj_count = len(self.timeline.beatmap.hit_objects)
                state = f"Difficulty: {v} | Objects: {obj_count}"
            
            rpc_icon = "icon_pre" if PREVIEW_VERSION else "icon"
            self.rpc_worker.set_presence({
                'details': details,
                'state': state,
                'large_image': rpc_icon,
                'start': self.app_start_time
            })
        except Exception:
            pass

    def load_game_config(self):
        path = self.resource_directory / "editor_config.json"

        default_config = {
            "window": {"width": 1400, "height": 820, "x": 100, "y": 100},
            "recent_projects": [],
            "settings": {"music_volume": 1.0, "fx_volume": 1.0, "ui_volume": 1.0, "event_default_order": "Before", "file_extension": ".txt", "update_channel": "Preview" if PREVIEW_VERSION else "Stable"},
            "colors": DEFAULT_COLORS
        }

        data = default_config.copy()
        if path.exists():
            try:
                with open(path, 'r') as f:
                    loaded_data = json.load(f)
                    for k, v in loaded_data.items():
                        if k == "colors":
                            merged_colors = DEFAULT_COLORS.copy()
                            if isinstance(v, dict):
                                for ck, cv in v.items():
                                    if ck in merged_colors:
                                        merged_colors[ck] = cv
                            data[k] = merged_colors
                        else:
                            data[k] = v
            except:
                pass
        
        w_data = data.get("window", {})
        loaded_window_width = int(w_data.get("width", 1400))
        loaded_window_height = int(w_data.get("height", 820))
        loaded_window_x = int(w_data.get("x", 100))
        loaded_window_y = int(w_data.get("y", 100))
        loaded_window_maximized = bool(w_data.get("is_maximized", False))
        self._startup_maximized_requested = loaded_window_maximized
        self._startup_fullscreen_requested = bool(w_data.get("is_fullscreen", False))
        
        self.recent_projects = [p for p in data.get("recent_projects", []) if isinstance(p, str) and p]
        
        s_data = data.get("settings", {})
        self.audio_backend = s_data.get("audio_backend", self.audio_engine.backend_name)
        if self.audio_backend not in ("BASS", "FMOD"):
            self.audio_backend = self.audio_engine.backend_name
        self.master_volume = s_data.get("master_volume", 1.0)
        self.music_volume = s_data.get("music_volume", 1.0)
        self.fx_volume = s_data.get("fx_volume", 1.0)
        self.ui_volume = s_data.get("ui_volume", 1.0)
        self.mute_event_sfx = s_data.get("mute_event_sfx", False)
        self.event_default_order = s_data.get("event_default_order", "Before")
        self.enable_3d_sound = s_data.get("enable_3d_sound", True)
        self.enable_visualizer = s_data.get("enable_visualizer", True)
        default_sidebar_mode = "Visualizer" if self.enable_visualizer else "None"
        self.sidebar_display_mode = s_data.get("sidebar_display_mode", default_sidebar_mode)
        if self.sidebar_display_mode not in ("Visualizer", "None", "Image/GIF"):
            self.sidebar_display_mode = default_sidebar_mode
        self.sidebar_media_filename = s_data.get("sidebar_media_filename", "")
        if not self.is_valid_sidebar_media_filename(self.sidebar_media_filename):
            self.sidebar_media_filename = ""
        self.enable_beatflash = s_data.get("enable_beatflash", True)
        self.auto_save = s_data.get("auto_save", False)
        self.enable_backups = s_data.get("enable_backups", True)
        self.disable_tooltips = s_data.get("disable_tooltips", False)
        QApplication.instance().setProperty("disable_tooltips", self.disable_tooltips)
        self.disable_collisions = s_data.get("disable_collisions", False)
        self.objects_follow_bpm_grid = s_data.get("objects_follow_bpm_grid", True)
        self.delay_60ms_enabled = s_data.get("delay_60ms_enabled", True)
        self.use_original_audio = s_data.get("use_original_audio", False)
        self.update_channel = s_data.get("update_channel", "Preview" if PREVIEW_VERSION else "Stable")
        if self.update_channel not in ("Stable", "Preview"):
            self.update_channel = "Preview" if PREVIEW_VERSION else "Stable"
        self.video_preview_enabled = s_data.get("video_preview_enabled", True)
        self.custom_notes_enabled = s_data.get("custom_notes_enabled", True)
        self.custom_notes, self.custom_note_tombstones = set_custom_note_registry(
            data.get("custom_notes", []),
            data.get("custom_note_tombstones", []),
        )
        self.project_view_mode = s_data.get("project_view_mode", "Cover View")
        if self.project_view_mode not in ("List View", "Cover View"):
            self.project_view_mode = "Cover View"
        if hasattr(self, "video_controller"):
            self.video_controller.enabled = self.video_preview_enabled
        self.enable_rpc = s_data.get("enable_rpc", True)
        self.file_extension_setting = s_data.get("file_extension", ".txt")
        self.official_editor_values = s_data.get("official_editor_values", False)
        self.timeline_visual_start = s_data.get("timeline_visual_start", 150)
        self.global_scale_preference = max(0.5, min(1.5, float(s_data.get("global_scale", 1.0))))
        target_screen = QApplication.screenAt(QPoint(
            loaded_window_x + loaded_window_width // 2,
            loaded_window_y + loaded_window_height // 2,
        )) or QApplication.primaryScreen()
        self.global_scale = automatic_global_scale(target_screen, self.global_scale_preference)
        self.grid_opacity = s_data.get("grid_opacity", 50)
        self.visualizer_opacity = s_data.get("visualizer_opacity", 10)
        self.side_menu_opacity = s_data.get("side_menu_opacity", 97)
        self.background_opacity = s_data.get("background_opacity", 20)
        self.preview_bg_opacity = s_data.get("preview_bg_opacity", 30)
        self.grid_thickness = s_data.get("grid_thickness", 2)
        self.lane_opacity = s_data.get("lane_opacity", 100)
        self.drop_shadow_mode = s_data.get("drop_shadow_mode", "None")
        self.background_blur = s_data.get("background_blur", 0)
        self.ui_bg_opacity = s_data.get("ui_bg_opacity", 0)
        self.ui_brightness = s_data.get("ui_brightness", 60)
        self.ui_bg_blur = s_data.get("ui_bg_blur", 0)
        self.current_background = s_data.get("current_background", "None")
        self.custom_accent_color = s_data.get("accent_color", DEFAULT_ACCENT_COLOR)
        apply_accent_color(self.custom_accent_color)
        
        QApplication.instance().setStyleSheet(get_scaled_stylesheet(BASE_APP_STYLESHEET, self.global_scale, self.ui_brightness))
        self.setStyleSheet(get_scaled_stylesheet(BASE_WINDOW_STYLESHEET, self.global_scale, self.ui_brightness))
        self.apply_global_scale_geometry()
        self.resize(loaded_window_width, loaded_window_height)
        self.move(loaded_window_x, loaded_window_y)
        if hasattr(self, "save_toast"):
            self.save_toast.update_scale()
        if hasattr(self, 'resources_window') and self.resources_window:
            self.resources_window.sync_display_style()
        
        loaded_colors = data.get("colors", {})
        self.current_colors = DEFAULT_COLORS.copy()
        for k, v in loaded_colors.items():
            if k in self.current_colors:
                if v in COLOR_PALETTE:
                    self.current_colors[k] = v
                elif isinstance(v, str) and v.startswith("#") and QColor(v).isValid():
                    self.current_colors[k] = QColor(v).name().upper()
                else:
                    self.current_colors[k] = DEFAULT_COLORS[k]

        loaded_keybinds = data.get("keybinds", {})
        self.current_keybinds = DEFAULT_KEYBINDS.copy()
        for k, v in loaded_keybinds.items():
            if k in self.current_keybinds:
                self.current_keybinds[k] = v

        if hasattr(self, 'timeline'):
            self.timeline.set_colors(self.current_colors)
            if hasattr(self.timeline, 'set_keybinds'):
                self.timeline.set_keybinds(self.current_keybinds)
        if hasattr(self, "refresh_custom_note_tools"):
            self.refresh_custom_note_tools()
        self.load_ui_background_image()
        self.apply_sidebar_display(self.sidebar_display_mode)

        self.update_ui_group_styles()
        if hasattr(self, 'start_screen') and self.start_screen:
            self.start_screen.update_theme()
        update_all_shadows(self)
    def save_game_config(self):
        if not getattr(self, '_is_initialized', False):
            return
            
        res_dir = self.resource_directory
        res_dir.mkdir(parents=True, exist_ok=True)
            
        path = res_dir / "editor_config.json"

        is_fullscreen = self.isFullScreen()
        is_maximized = self._fullscreen_restore_maximized if is_fullscreen else self.isMaximized()
        saved_geometry = self.normalGeometry() if is_fullscreen or is_maximized else self.geometry()
        w_geo = {
            "width": saved_geometry.width(),
            "height": saved_geometry.height(),
            "x": saved_geometry.x(),
            "y": saved_geometry.y(),
            "is_maximized": is_maximized,
            "is_fullscreen": is_fullscreen
        }
        data = {
            "window": w_geo,
            "recent_projects": self.recent_projects,
            "settings": {
                "master_volume": getattr(self, 'master_volume', 1.0),
                "music_volume": self.music_volume, 
                "fx_volume": self.fx_volume,
                "ui_volume": self.ui_volume,
                "mute_event_sfx": getattr(self, 'mute_event_sfx', False),
                "event_default_order": self.event_default_order,
                "enable_3d_sound": self.enable_3d_sound,
                "enable_visualizer": self.enable_visualizer,
                "sidebar_display_mode": getattr(self, "sidebar_display_mode", "Visualizer"),
                "sidebar_media_filename": getattr(self, "sidebar_media_filename", ""),
                "enable_beatflash": self.enable_beatflash,
                "auto_save": getattr(self, 'auto_save', False),
                "enable_backups": getattr(self, 'enable_backups', True),
                "disable_tooltips": getattr(self, 'disable_tooltips', False),
                "disable_collisions": self.disable_collisions,
                "objects_follow_bpm_grid": getattr(self, 'objects_follow_bpm_grid', True),
                "delay_60ms_enabled": self.delay_60ms_enabled,
                "use_original_audio": getattr(self, 'use_original_audio', False),
                "audio_backend": self.audio_backend,
                "update_channel": getattr(self, "update_channel", "Preview" if PREVIEW_VERSION else "Stable"),
                "video_preview_enabled": getattr(self, "video_preview_enabled", True),
                "custom_notes_enabled": getattr(self, "custom_notes_enabled", True),
                "project_view_mode": getattr(self, "project_view_mode", "Cover View"),
                "enable_rpc": self.enable_rpc,
                "file_extension": self.file_extension_setting,
                "official_editor_values": self.official_editor_values,
                "timeline_visual_start": self.timeline_visual_start,
                "global_scale": self.global_scale_preference,
                "grid_opacity": self.grid_opacity,
                "visualizer_opacity": self.visualizer_opacity,
                "side_menu_opacity": getattr(self, "side_menu_opacity", 97),
                "background_opacity": self.background_opacity,
                "preview_bg_opacity": self.preview_bg_opacity,
                "grid_thickness": self.grid_thickness,
                "lane_opacity": getattr(self, "lane_opacity", 100),
                "drop_shadow_mode": getattr(self, "drop_shadow_mode", "None"),
                "background_blur": getattr(self, "background_blur", 0),
                "ui_bg_opacity": getattr(self, "ui_bg_opacity", 0),
                "ui_bg_blur": getattr(self, "ui_bg_blur", 0),
                "ui_brightness": getattr(self, "ui_brightness", 60),
                "current_background": self.current_background,
                "accent_color": getattr(self, "custom_accent_color", DEFAULT_ACCENT_COLOR)
            },
            "colors": self.current_colors,
            "keybinds": getattr(self, "current_keybinds", DEFAULT_KEYBINDS.copy()),
            "custom_notes": getattr(self, "custom_notes", []),
            "custom_note_tombstones": getattr(self, "custom_note_tombstones", []),
        }
        
        try:
            with open(path, 'w') as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            print(f"LOAD UI BG ERROR: {e}")
            import traceback
            traceback.print_exc()

    def add_to_recent(self, path):
        str_path = str(path)
        if str_path in self.recent_projects:
            self.recent_projects.remove(str_path)
        self.recent_projects.insert(0, str_path)
        self.save_game_config()

    def start_view_transition(self, action):
        if self._view_transition_active:
            return
        self._view_transition_active = True
        self._view_transition_phase = "out"
        self._view_transition_elapsed = 0.0
        self._view_transition_last_tick = time.perf_counter()
        self._view_transition_action = action
        self._view_transition_targets = []
        for widget, dx, dy in (
            (self.gb_proj, -14, 0),
            (self.tab_stack_widget, -14, 0),
            (self.btn_save, -14, 0),
            (self.btn_delete, -14, 0),
            (self.btn_settings, -14, 0),
            (self.play_container, 0, -7),
            (self.tool_group_widget, 0, -7),
            (self.timeline_scrollbar, 0, -5),
            (self.start_screen.lbl_title, 0, -10),
            (self.start_screen.lbl_recent, 0, -8),
            (self.start_screen.combo_view, 0, -8),
            (self.start_screen.combo_sort, 0, -8),
            (self.start_screen.list_widget, 0, 12),
        ):
            effect = None
            if widget is not self.start_screen.list_widget and widget.graphicsEffect() is None:
                effect = QGraphicsOpacityEffect(widget)
                effect.setOpacity(1.0)
                widget.setGraphicsEffect(effect)
            self._view_transition_targets.append((widget, effect, QPoint(widget.pos()), dx, dy))
        self._view_transition_curtain.setGeometry(self.centralWidget().rect())
        self._view_transition_curtain.set_progress(0.0)
        self._view_transition_curtain.show()
        self._view_transition_curtain.raise_()
        self._view_transition_timer.start()

    def advance_view_transition(self):
        duration = 0.13 if self._view_transition_phase == "out" else 0.17
        now = time.perf_counter()
        self._view_transition_elapsed += min(0.035, max(0.0, now - self._view_transition_last_tick))
        self._view_transition_last_tick = now
        progress = min(1.0, self._view_transition_elapsed / duration)
        eased = progress * progress * (3.0 - 2.0 * progress)
        visibility = 1.0 - eased if self._view_transition_phase == "out" else eased
        for widget, effect, origin, dx, dy in self._view_transition_targets:
            if effect is not None:
                effect.setOpacity(visibility)
            widget.move(origin + QPoint(round(dx * (1.0 - visibility)), round(dy * (1.0 - visibility))))
        self._view_transition_curtain.set_progress(1.0 - visibility)
        if progress < 1.0:
            return
        if self._view_transition_phase == "out":
            action = self._view_transition_action
            self._view_transition_action = None
            self._view_transition_phase = "in"
            self._view_transition_timer.stop()
            try:
                action()
            finally:
                self._view_transition_elapsed = 0.0
                self._view_transition_last_tick = time.perf_counter()
                self._view_transition_timer.start()
            return
        self._view_transition_timer.stop()
        for widget, effect, origin, dx, dy in self._view_transition_targets:
            widget.move(origin)
            if effect is not None:
                widget.setGraphicsEffect(None)
        self._view_transition_targets.clear()
        self._view_transition_curtain.hide()
        self.sidebar_vis_viewport.update()
        self.sidebar_vis.update()
        self._view_transition_active = False
        self._view_transition_phase = ""

    def transition_to_project(self, path):
        if self._view_transition_active or self._project_transition_loading or self._project_transition_pending:
            return
        if self.start_screen.isVisible():
            self._project_video_visible = False
            self._project_transition_loading = True
            try:
                self.load_project_from_path(path, keep_project_select=True)
            finally:
                self._project_transition_loading = False
            self._project_transition_pending = True
            self.finish_pending_project_transition()
        else:
            self.load_project_from_path(path)

    def finish_pending_project_transition(self):
        if not self._project_transition_pending or not self.video_controller.ready_for_transition():
            return
        self._project_transition_pending = False
        self.video_controller.prepare_transition_frame()
        self.start_view_transition(self.show_timeline_from_project_select)

    def open_recent_popup(self):
        if self._view_transition_active or self._project_transition_loading or self._project_transition_pending:
            return
        if self.start_screen.isVisible():
            if not getattr(self, 'current_chart', None):
                return
            self.start_view_transition(self.show_timeline_from_project_select)
        else:
            self.start_view_transition(self.show_project_select_from_timeline)

    def show_timeline_from_project_select(self):
        self.start_screen.setVisible(False)
        self.project_select_backdrop.setVisible(False)
        self.update_project_select_rendering()
        self.update_ui_from_metadata()
        self.update_ui_state()
        self._project_video_visible = True
        self.timeline.repaint()
        self.timeline.setFocus()

    def show_project_select_from_timeline(self):
        if self._flyout_panel is not None:
            self.close_flyout(immediate=True)
        if self.is_playing:
            self.toggle_play()
        self.sidebar_vis.reset()
        self.start_screen.load_projects()
        self._project_video_visible = False
        self.project_select_backdrop.setVisible(True)
        self.project_select_backdrop.raise_()
        self.start_screen.setVisible(True)
        self.start_screen.raise_()
        self.update_project_select_rendering()
        self.stack_meta_timing.setCurrentWidget(self.gb_meta)
        self.btn_tab_meta.setChecked(True)
        self.btn_tab_timing.setChecked(False)
        self.update_ui_state()
    def get_effective_music_volume(self):
        return getattr(self, 'music_volume', 1.0) * getattr(self, 'master_volume', 1.0)

    def get_effective_fx_volume(self):
        return getattr(self, 'fx_volume', 1.0) * getattr(self, 'master_volume', 1.0)

    def get_effective_ui_volume(self):
        return getattr(self, 'ui_volume', 1.0) * getattr(self, 'master_volume', 1.0)

    def stop_music_playback(self, release=False):
        self.reset_metronome_schedule()
        if release:
            self._playback_audio_key = None
        stream = getattr(self, 'current_playback_channel', None)
        if not stream:
            return
        stream.stop()
        if release:
            stream.free()
            self.current_playback_channel = None

    def update_live_music_volume(self):
        eff_music = self.get_effective_music_volume()
        if getattr(self, 'current_playback_channel', None):
            try: self.current_playback_channel.set_volume(eff_music)
            except: pass

    def set_master_volume_live(self, vol):
        self.master_volume = vol
        self.update_live_music_volume()
        eff_ui = self.get_effective_ui_volume()
        eff_fx = self.get_effective_fx_volume()
        for name, sound in self.sounds.items():
            if name.startswith("UI"):
                try: sound.set_volume(eff_ui)
                except: pass
            else:
                try: sound.set_volume(eff_fx)
                except: pass
        for channel in getattr(self, 'active_hold_sounds', {}).values():
            try: channel.set_volume(eff_fx, eff_fx)
            except: pass

    def set_music_volume_live(self, vol):
        self.music_volume = vol
        self.update_live_music_volume()

    def set_fx_volume_live(self, vol):
        self.fx_volume = vol
        eff_fx = self.get_effective_fx_volume()
        for name, sound in self.sounds.items():
            if not name.startswith("UI"):
                try: sound.set_volume(eff_fx)
                except: pass
        for channel in getattr(self, 'active_hold_sounds', {}).values():
            try: channel.set_volume(eff_fx, eff_fx)
            except: pass

    def open_resources_window(self):
        if self.start_screen.isVisible():
            return
        if self._flyout_panel is not None and self._flyout_panel is self.resources_window:
            if self._flyout_closing:
                self.show_flyout(self.resources_window, 390)
            else:
                self.close_flyout()
            return
        if self._flyout_panel is not None:
            self.close_flyout(on_closed=self.open_resources_window)
            return
        if self.resources_window is None:
            self.resources_window = ResourcesWindow(
                self,
                self.audio_label,
                self.cover_label,
                self.video_label,
                embedded=True,
            )
            self.resources_window.setParent(self.timeline_container, Qt.WindowType.Widget)
            self.resources_window.hide()
            self.resources_window.finished.connect(self.on_resources_finished)
        self.show_flyout(self.resources_window, 390)

    def on_resources_finished(self, result):
        if self._flyout_panel is self.resources_window:
            self.stop_flyout_animation()
            self._flyout_panel = None
            self._flyout_width = 0
            self.update_flyout_buttons()

    def update_flyout_buttons(self):
        panel = getattr(self, '_flyout_panel', None)
        if hasattr(self, 'btn_resources'):
            self.btn_resources.setText('Close Resources' if panel is not None and panel is self.resources_window and not self._flyout_closing else 'Open Resources')
        if hasattr(self, 'btn_settings'):
            self.btn_settings.setText('Close Settings' if panel is not None and panel is getattr(self, 'settings_dialog', None) and not self._flyout_closing else 'Open Settings')

    def flyout_geometry(self):
        scale = self.global_scale
        margin = max(4, int(round(10 * scale)))
        desired_width = max(1, int(round(self._flyout_width * scale)))
        panel = self._flyout_panel
        content = getattr(panel, 'settings_content_widget', None) or getattr(panel, 'content_widget', None)
        scroll_area = getattr(panel, 'settings_scroll_area', None) or getattr(panel, 'resource_scroll_area', None)
        if content is not None and scroll_area is not None:
            panel_margins = panel.layout().contentsMargins()
            desired_width = max(
                desired_width,
                content.minimumSizeHint().width()
                + panel_margins.left() + panel_margins.right()
                + scroll_area.frameWidth() * 2
                + scroll_area.verticalScrollBar().sizeHint().width(),
            )
        width = min(max(1, self.timeline.width() - margin * 2), desired_width)
        available_height = max(1, self.timeline.height() - margin * 2)
        height = available_height
        if self._flyout_panel is self.resources_window and self.resources_window is not None:
            content_height = self.resources_window.content_widget.sizeHint().height()
            desired_height = content_height + int(round(62 * scale))
            height = min(available_height, max(int(round(300 * scale)), desired_height))
        return QRectF(margin, max(margin, (self.timeline.height() - height) // 2), width, height).toRect()

    def position_flyout(self):
        panel = getattr(self, '_flyout_panel', None)
        if panel is None:
            return
        target = self.flyout_geometry().translated(self.timeline.pos())
        closed_x = self.timeline.x() - target.width()
        x = int(round(closed_x + (target.x() - closed_x) * self._flyout_progress))
        target.moveLeft(x)
        if panel.geometry() != target:
            panel.setGeometry(target)

    def stop_flyout_animation(self):
        self._flyout_animation_active = False

    def animate_flyout(self, opening):
        self._flyout_animation_from = self._flyout_progress
        self._flyout_animation_to = 1.0 if opening else 0.0
        self._flyout_animation_elapsed = 0.0
        self._flyout_animation_last_tick = time.perf_counter()
        self._flyout_animation_duration = 0.72 if opening else 0.30
        self._flyout_animation_active = True
        self.timeline.update()
        if not self.timeline.isVisible():
            QTimer.singleShot(max(1, int(round(1000 / max(60, TARGET_FPS)))), self.advance_hidden_flyout_animation)

    def advance_hidden_flyout_animation(self):
        if self._flyout_animation_active and not self.timeline.isVisible():
            self.advance_flyout_animation(time.perf_counter())
            if self._flyout_animation_active:
                QTimer.singleShot(max(1, int(round(1000 / max(60, TARGET_FPS)))), self.advance_hidden_flyout_animation)

    def advance_flyout_animation(self, now):
        if not self._flyout_animation_active:
            return
        self._flyout_animation_elapsed += min(0.035, max(0.0, now - self._flyout_animation_last_tick))
        self._flyout_animation_last_tick = now
        linear = min(1.0, self._flyout_animation_elapsed / self._flyout_animation_duration)
        if self._flyout_animation_to > self._flyout_animation_from:
            damping = 0.56
            frequency = 17.5
            damped_frequency = frequency * math.sqrt(1.0 - damping * damping)
            phase = math.atan(math.sqrt(1.0 - damping * damping) / damping)
            eased = 1.0 - math.exp(-damping * frequency * linear) * math.sin(damped_frequency * linear + phase) / math.sqrt(1.0 - damping * damping)
        else:
            eased = 1.0 - (1.0 - linear) ** 3
        self._flyout_progress = max(-0.08, min(1.16, self._flyout_animation_from + (self._flyout_animation_to - self._flyout_animation_from) * eased))
        self.position_flyout()
        if not self._flyout_closing and self._flyout_animation_to == 1.0 and not self._flyout_reveal_started and self._flyout_progress >= 0.72:
            self._flyout_reveal_started = True
            animate_panel_reveal(self._flyout_panel)
        if linear >= 1.0:
            self._flyout_progress = self._flyout_animation_to
            self._flyout_animation_active = False
            self.position_flyout()
            if self._flyout_closing:
                self.complete_flyout_close()
            elif self._flyout_animation_to == 1.0 and not self._flyout_reveal_started:
                self._flyout_reveal_started = True
                animate_panel_reveal(self._flyout_panel)

    def reset_flyout_scroll(self, panel):
        scroll_area = getattr(panel, 'settings_scroll_area', None) or getattr(panel, 'resource_scroll_area', None)
        if scroll_area is not None:
            scroll_area.sc_reset_to_native()
            scrollbar = scroll_area.verticalScrollBar()
            scrollbar.setValue(scrollbar.minimum())
            scroll_area.sc_reset_to_native()

    def show_flyout(self, panel, width):
        if self._flyout_panel is panel:
            self._flyout_next = None
            self._flyout_closing = False
            self._flyout_reveal_started = False
            self._flyout_width = width
            self.reset_flyout_scroll(panel)
            self.position_flyout()
            prepare_panel_reveal(panel)
            self.update_flyout_buttons()
            self.animate_flyout(True)
            return
        self._flyout_panel = panel
        self._flyout_width = width
        self._flyout_closing = False
        self._flyout_reveal_started = False
        self._flyout_progress = 0.0
        self.position_flyout()
        panel.show()
        panel.raise_()
        self.update_flyout_buttons()
        self.reset_flyout_scroll(panel)
        self.position_flyout()
        prepare_panel_reveal(panel)
        self.animate_flyout(True)

    def complete_flyout_close(self):
        panel = self._flyout_panel
        if panel is None:
            return
        next_action = self._flyout_next
        accept = self._flyout_accept
        self._flyout_next = None
        self._flyout_panel = None
        self._flyout_width = 0
        self._flyout_closing = False
        self._flyout_animation_active = False
        self.update_flyout_buttons()
        if panel is getattr(self, 'settings_dialog', None):
            panel._flyout_finishing = True
            try:
                if accept:
                    panel.accept()
                else:
                    panel.reject()
            finally:
                panel._flyout_finishing = False
        else:
            panel.hide()
        if next_action is not None:
            next_action()

    def close_flyout(self, immediate=False, on_closed=None, accept=False):
        panel = getattr(self, '_flyout_panel', None)
        if panel is None:
            if on_closed is not None:
                on_closed()
            return
        if on_closed is not None:
            self._flyout_next = on_closed
        if self._flyout_closing and not immediate:
            return
        self._flyout_accept = accept
        if immediate:
            self._flyout_next = None
            self._flyout_closing = True
            self.complete_flyout_close()
        else:
            self._flyout_closing = True
            self.update_flyout_buttons()
            clear_panel_reveal(panel)
            self.animate_flyout(False)

    def open_video_configuration(self):
        if not self.project_folder or not find_project_video(self.project_folder):
            return
        existing = self.video_configuration_window
        if existing:
            try:
                if existing.isVisible():
                    existing.raise_()
                    existing.activateWindow()
                    return
            except RuntimeError:
                self.video_configuration_window = None
        self.video_configuration_window = VideoConfigurationWindow(self)
        show_in_main_window(self.video_configuration_window)

    def set_video_preview_enabled(self, enabled):
        self.video_preview_enabled = bool(enabled)
        if hasattr(self, "video_controller"):
            self.video_controller.set_enabled(self.video_preview_enabled)

    def set_60ms_delay_enabled(self, enabled):
        enabled = bool(enabled)
        if enabled == self.delay_60ms_enabled:
            return
        delta_ms = 60 if enabled else -60
        shifted_current_chart = bool(
            self.current_chart
            and (
                self.current_chart.created
                or self.current_chart.hit_objects
                or self.current_chart.unsaved
            )
        )
        if shifted_current_chart and hasattr(self, 'timeline'):
            self.timeline.shift_undo_history(delta_ms)
        for chart in self.beatmaps.values():
            if chart.created or chart.hit_objects or chart.unsaved:
                chart.shift_timeline(delta_ms)
        self.delay_60ms_enabled = enabled
        if shifted_current_chart and hasattr(self, 'timeline'):
            self.timeline.gp_visual_times.clear()
            self.timeline.visual_interpolating_objects.clear()
            self.timeline.bpm_interpolating.clear()
            self.timeline.selection_target_bounds = None
            self.timeline.selection_current_bounds = None
            self.timeline.selection_last_drawn_rect = None
            self.timeline._force_cache_update = True
            self.timeline.update_caches_if_needed()
            self.update_bpm_list()
            self.sync_audio_to_time(force_play=self.is_playing)
            self.timeline.update_scrollbar()
            self.timeline.update()

    def toggle_video_preview(self):
        self.set_video_preview_enabled(not getattr(self, "video_preview_enabled", True))

    def restore_beatmap_backup(self, difficulty, backup_path):
        if not self.project_folder:
            return False, "No project is currently open."
        chart = self.beatmaps.get(difficulty)
        if not chart or not chart.created:
            return False, f"The {difficulty} difficulty no longer exists."

        try:
            backup_path = Path(backup_path).resolve()
            backup_directory = get_beatmap_backup_directory(self.project_folder, difficulty).resolve()
            if backup_path.parent != backup_directory or not backup_path.is_file():
                return False, "The selected backup is invalid or no longer exists."

            validation = BeatmapData(difficulty)
            if not validation.load(backup_path.parent, backup_path.name):
                return False, "The selected backup could not be read."

            if not self.wait_for_pending_saves():
                return False, "Pending beatmap saves failed."

            destination = self.project_folder / Path(chart.get_filename()).name
            temporary = destination.with_name(f".{destination.name}.restore-{time.time_ns()}.tmp")
            with self.save_io_lock:
                try:
                    shutil.copy2(backup_path, temporary)
                    os.replace(temporary, destination)
                finally:
                    if temporary.exists():
                        temporary.unlink()

            restored_chart = BeatmapData(difficulty)
            if not restored_chart.load(self.project_folder, destination.name):
                return False, "The restored beatmap could not be reloaded."
            if self.delay_60ms_enabled:
                restored_chart.shift_timeline(60)

            is_current = (
                self.current_chart is not None
                and self.current_chart.difficulty_key == difficulty
            )
            self.beatmaps[difficulty] = restored_chart
            if is_current:
                self.change_difficulty(difficulty)
            else:
                self.update_ui_state()
                self.update_window_title()
            self.update_bmap_file()
            return True, ""
        except Exception as e:
            return False, f"Failed to restore the backup:\n{e}"

    def is_valid_sidebar_media_filename(self, filename):
        return (
            isinstance(filename, str)
            and bool(filename)
            and Path(filename).name == filename
            and not any(character in filename for character in "/\\:")
            and Path(filename).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
            and filename.casefold() not in RESERVED_SIDEBAR_MEDIA_FILENAMES
        )

    def get_sidebar_media_path(self):
        filename = getattr(self, "sidebar_media_filename", "")
        if not self.is_valid_sidebar_media_filename(filename):
            return None
        path = self.resource_directory / filename
        return path if path.is_file() else None

    def apply_sidebar_display(self, mode, media_path=None):
        normalized_mode = mode if mode in ("Visualizer", "None", "Image/GIF") else "Visualizer"
        self.sidebar_display_mode = normalized_mode
        path = Path(media_path) if media_path else self.get_sidebar_media_path()
        if hasattr(self, "sidebar_vis_viewport"):
            self.sidebar_vis_viewport.set_display(normalized_mode, path)
        if self.isVisible() and hasattr(self, "project_select_frame_timer"):
            self.update_project_select_rendering()
        if hasattr(self, "vis_worker") and hasattr(self, "update_visualizer_worker_state"):
            self.update_visualizer_worker_state()

    def import_sidebar_media(self, source_path):
        source = Path(source_path)
        if source.name.casefold() in RESERVED_SIDEBAR_MEDIA_FILENAMES:
            raise ValueError(f"{source.name} is reserved by the editor. Choose a different filename.")
        reader = QImageReader(str(source))
        if not self.is_valid_sidebar_media_filename(source.name) or not source.is_file() or not reader.canRead():
            raise ValueError("The selected file is not a readable image or GIF.")
        filename = source.name
        destination = self.resource_directory / filename
        previous_path = self.get_sidebar_media_path()
        already_stored = source.resolve() == destination.resolve()
        if not already_stored and destination.exists() and destination != previous_path:
            raise FileExistsError(f"A resource named {filename} already exists. Choose a different filename.")
        self.resource_directory.mkdir(parents=True, exist_ok=True)
        temporary = self.resource_directory / f".{filename}.{uuid.uuid4().hex}.tmp"
        if hasattr(self, "sidebar_vis_viewport"):
            self.sidebar_vis_viewport.release_media()
        try:
            if not already_stored:
                shutil.copy2(source, temporary)
                os.replace(temporary, destination)
            if previous_path is not None and previous_path != destination:
                previous_path.unlink()
        except Exception:
            if not already_stored and destination != previous_path:
                destination.unlink(missing_ok=True)
            if previous_path is not None and previous_path.is_file():
                self.apply_sidebar_display(self.sidebar_display_mode, previous_path)
            raise
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        self.sidebar_media_filename = filename
        self.apply_sidebar_display("Image/GIF")
        return destination

    def visualizer_analysis_enabled(self):
        return (
            getattr(self, "sidebar_display_mode", "Visualizer") == "Visualizer"
            or getattr(self, "visualizer_opacity", 0) > 0
        )

    def ensure_settings_panel(self):
        dialog = getattr(self, 'settings_dialog', None)
        if dialog is not None:
            return dialog
        dialog = SettingsDialog(
            self,
            self.global_scale_preference, getattr(self, 'master_volume', 1.0), self.music_volume, self.fx_volume, self.ui_volume, self.current_colors, self.resource_directory,
            self.event_default_order, self.enable_3d_sound,
            self.enable_visualizer, self.enable_beatflash, getattr(self, 'auto_save', False), self.file_extension_setting,
            self.grid_opacity, self.visualizer_opacity, self.background_opacity,
            self.grid_thickness, self.current_background, self.preview_bg_opacity,
            getattr(self, 'lane_opacity', 100), getattr(self, 'background_blur', 0),
            getattr(self, 'ui_brightness', 60),
            getattr(self, 'current_keybinds', None),
            getattr(self, "custom_notes_enabled", True),
            getattr(self, "custom_notes", []),
            getattr(self, "custom_note_tombstones", []),
            display_scale=self.global_scale,
        )
        dialog.hide()
        dialog.setStyleSheet(self.styleSheet())
        dialog.finished.connect(self.on_settings_finished)
        dialog.setParent(self.timeline_container, Qt.WindowType.Widget)
        dialog.hide()
        dialog.sync_display_style()
        dialog.capture_state()
        self.settings_dialog = dialog
        return dialog

    def open_settings(self):
        if self._flyout_panel is getattr(self, 'settings_dialog', None) and self._flyout_panel is not None:
            if self._flyout_closing:
                self.show_flyout(self.settings_dialog, 620)
            else:
                self.close_flyout()
            return
        if self._flyout_panel is not None:
            self.close_flyout(on_closed=self.open_settings)
            return

        self._old_settings_master_vol = getattr(self, 'master_volume', 1.0)
        self._old_settings_music_vol = self.music_volume
        self._old_settings_fx_vol = self.fx_volume
        self._old_settings_ui_vol = self.ui_volume
        self._old_settings_grid_opacity = self.grid_opacity
        self._old_settings_vis_opacity = self.visualizer_opacity
        self._old_settings_side_menu_opacity = getattr(self, 'side_menu_opacity', 97)
        self._old_settings_bg_opacity = self.background_opacity
        self._old_settings_preview_bg_opacity = getattr(self, 'preview_bg_opacity', 30)
        self._old_settings_grid_thick = self.grid_thickness
        self._old_settings_lane_opacity = getattr(self, 'lane_opacity', 100)
        self._old_settings_background_blur = getattr(self, 'background_blur', 0)
        self._old_settings_timeline_start = getattr(self, 'timeline_visual_start', 150)
        self._old_settings_shadow_mode = getattr(self, 'drop_shadow_mode', "None")
        self._old_settings_sidebar_display_mode = getattr(self, "sidebar_display_mode", "Visualizer")
        self._old_settings_sidebar_media_filename = getattr(self, "sidebar_media_filename", "")
        self._old_settings_ui_brightness = self.ui_brightness
        
        dialog = self.ensure_settings_panel()
        dialog.prepare_reopen()
        self.show_flyout(dialog, 620)

    def on_settings_finished(self, res):
        dialog = getattr(self, 'settings_dialog', None)
        if not dialog: return
        if self._flyout_panel is dialog:
            self.stop_flyout_animation()
            self._flyout_panel = None
            self._flyout_width = 0
            self.update_flyout_buttons()
        if not dialog.has_changes():
            return
        if res == QDialog.DialogCode.Accepted:
            new_scale = dialog.get_scale()
            if abs(new_scale - self.global_scale_preference) > 0.001:
                self.global_scale_preference = new_scale
                self.apply_automatic_global_scale()
            
            self.master_volume, self.music_volume, self.fx_volume, self.ui_volume = dialog.get_volumes()
            self.audio_backend = dialog.get_audio_backend()
            eff_music = self.get_effective_music_volume()
            eff_ui = self.get_effective_ui_volume()
            eff_fx = self.get_effective_fx_volume()
            
            self.current_colors = dialog.get_colors()
            if hasattr(dialog, 'get_keybinds'):
                self.current_keybinds = dialog.get_keybinds()
            self.custom_notes_enabled = dialog.get_custom_notes_enabled()
            self.freeze_custom_note_raw_lines()
            self.custom_notes, self.custom_note_tombstones = set_custom_note_registry(
                dialog.get_custom_notes(),
                dialog.get_custom_note_tombstones(),
            )
            self.refresh_custom_note_objects()
            self.refresh_custom_note_tools()
            self.event_default_order = dialog.get_event_default_order()
            self.enable_3d_sound = dialog.chk_3d_sound.isChecked()
            self.sidebar_display_mode = dialog.get_sidebar_display_mode()
            self.sidebar_media_filename = dialog.get_sidebar_media_filename()
            self.enable_visualizer = self.visualizer_analysis_enabled()
            self.apply_sidebar_display(self.sidebar_display_mode)
            self.update_visualizer_worker_state()
            self.set_video_preview_enabled(dialog.get_video_preview_enabled())
            self.enable_beatflash = dialog.chk_beatflash.isChecked()
            self.auto_save = dialog.get_auto_save()
            self.enable_backups = dialog.get_backups()
            self.disable_tooltips = dialog.get_disable_tooltips()
            QApplication.instance().setProperty("disable_tooltips", self.disable_tooltips)
            self.disable_collisions = dialog.get_disable_collisions()
            self.objects_follow_bpm_grid = dialog.get_objects_follow_bpm_grid()
            self.set_60ms_delay_enabled(dialog.get_60ms_delay())
            self.use_original_audio = dialog.get_use_original_audio()
            if not MICROSOFT_STORE_BUILD:
                self.update_channel = dialog.get_update_channel()
            self.enable_rpc = dialog.chk_rpc.isChecked()
            self.update_rpc_state()
            self.file_extension_setting = dialog.get_file_extension()
            self.official_editor_values = dialog.get_official_editor_values()
            self.timeline_visual_start = dialog.slider_playback_pos.value()
            self.grid_opacity = dialog.get_grid_opacity()
            self.visualizer_opacity = dialog.get_visualizer_opacity()
            self.side_menu_opacity = dialog.get_side_menu_opacity()
            self.timeline.side_panel.set_sidebar_opacity(self.side_menu_opacity)
            self.background_opacity = dialog.get_background_opacity()
            self.preview_bg_opacity = dialog.get_preview_bg_opacity()
            self.grid_thickness = dialog.get_grid_thickness()
            self.lane_opacity = dialog.get_lane_opacity()
            self.ui_brightness = dialog.get_ui_brightness()
            self.timeline.side_panel.update_style()
            self.current_background = dialog.get_background()
            
            if getattr(self, 'current_playback_channel', None):
                self.current_playback_channel.set_volume(eff_music)
            for name, sound in self.sounds.items():
                if name.startswith("UI"):
                    sound.set_volume(eff_ui)
                else:
                    sound.set_volume(eff_fx)
            
            self.timeline.set_colors(self.current_colors)
            if hasattr(self.timeline, 'set_keybinds'):
                self.timeline.set_keybinds(getattr(self, 'current_keybinds', DEFAULT_KEYBINDS.copy()))
            
            self.background_blur = dialog.get_background_blur()

            if hasattr(self, 'btn_play'):
                self.btn_play.setText("Play / Pause")

            self.save_game_config()
            
            if dialog.sounds_changed or getattr(dialog, "custom_hitsounds_changed", False):
                self.load_sounds()
            
            self.timeline.update()
            self.timeline.side_panel.update_style()

            if hasattr(self, 'start_screen') and self.start_screen:
                self.start_screen.update_theme()
        else:
            self.master_volume = getattr(self, '_old_settings_master_vol', 1.0)
            self.set_music_volume_live(getattr(self, '_old_settings_music_vol', 1.0))
            self.ui_volume = getattr(self, '_old_settings_ui_vol', 1.0)
            self.set_fx_volume_live(getattr(self, '_old_settings_fx_vol', 1.0))
            eff_music = self.get_effective_music_volume()
            eff_ui = self.get_effective_ui_volume()
            eff_fx = self.get_effective_fx_volume()
            for name, sound in self.sounds.items():
                if name.startswith("UI"):
                    sound.set_volume(eff_ui)
                else:
                    sound.set_volume(eff_fx)
            self.grid_opacity = getattr(self, '_old_settings_grid_opacity', 50)
            self.visualizer_opacity = getattr(self, '_old_settings_vis_opacity', 10)
            self.sidebar_media_filename = getattr(self, '_old_settings_sidebar_media_filename', "")
            self.apply_sidebar_display(getattr(self, '_old_settings_sidebar_display_mode', "Visualizer"))
            self.enable_visualizer = self.visualizer_analysis_enabled()
            self.update_visualizer_worker_state()
            self.side_menu_opacity = getattr(self, '_old_settings_side_menu_opacity', 97)
            self.timeline.side_panel.set_sidebar_opacity(self.side_menu_opacity)
            self.background_opacity = getattr(self, '_old_settings_bg_opacity', 20)
            self.preview_bg_opacity = getattr(self, '_old_settings_preview_bg_opacity', 30)
            self.grid_thickness = getattr(self, '_old_settings_grid_thick', 2)
            self.lane_opacity = getattr(self, '_old_settings_lane_opacity', 100)
            self.background_blur = getattr(self, '_old_settings_background_blur', 0)
            self.timeline_visual_start = getattr(self, '_old_settings_timeline_start', 150)
            self.drop_shadow_mode = getattr(self, '_old_settings_shadow_mode', "None")
            self.apply_ui_brightness(self._old_settings_ui_brightness)
            if self.background_opacity <= 0:
                self.timeline.release_background_image()
            elif not self.timeline.bg_image_path:
                self.timeline.load_background_image()
            schedule_shadow_update(self)
            if hasattr(self, 'timeline'):
                self.timeline.update_color_objects()
            if hasattr(self, 'start_screen') and self.start_screen:
                self.start_screen.update_theme()

        if res == QDialog.DialogCode.Accepted:
            dialog.capture_state()
        else:
            dialog.restore_state()

    def keyReleaseEvent(self, e: QKeyEvent):
        if not e.isAutoRepeat():
            self.pressed_keys.discard(e.key())
        if e.isAutoRepeat():
            e.ignore()
            return
        
        if e.key() == Qt.Key.Key_Z or e.key() == Qt.Key.Key_Y:
            if hasattr(self, 'undo_redo_timer') and self.undo_redo_timer.isActive():
                self.undo_redo_timer.stop()
        
        super().keyReleaseEvent(e)
        
    def perform_undo_redo_action(self):
        if not hasattr(self, 'current_undo_key'): return
        
        key, modifiers = self.current_undo_key
        
        if key == Qt.Key.Key_Z:
             if modifiers & Qt.KeyboardModifier.ControlModifier and modifiers & Qt.KeyboardModifier.ShiftModifier:
                 self.timeline.redo()
             elif modifiers & Qt.KeyboardModifier.ControlModifier:
                 self.timeline.undo()
        elif key == Qt.Key.Key_Y:
             if modifiers & Qt.KeyboardModifier.ControlModifier:
                 self.timeline.redo()
                 
    def update_window_title(self):
        title = f"CBM Editor {VERSION_NUMBER}"
        if PREVIEW_VERSION:
            title += " -PREVIEW-"
        
        project_folder = getattr(self, 'project_folder', None)
        if project_folder:
            title += f" [{project_folder.name}]"
            
        current_chart = getattr(self, 'current_chart', None)
        if current_chart and current_chart.unsaved:
            title += " *"
            
        if self.windowTitle() != title:
            self.setWindowTitle(title)
    def mark_unsaved(self, invalidate_timeline=True):
        if self.current_chart:
            self.current_chart._edit_revision = getattr(self.current_chart, '_edit_revision', 0) + 1
            if not self.current_chart.unsaved:
                self.current_chart.unsaved = True
                self.update_window_title()
        if invalidate_timeline and hasattr(self, 'timeline'):
            self.timeline._undo_chunks_dirty = True
            if not getattr(self.timeline, 'dragging_objects', False) and not getattr(self.timeline, 'dragging_bpm_tag', None):
                self.timeline._force_cache_update = True

    def mark_saved(self):
        if self.current_chart:
            self.current_chart.unsaved = False
            self.update_window_title()

    def update_ui_state(self):
        has_chart = self.current_chart is not None and not self.start_screen.isVisible()
        if not has_chart and self._flyout_panel is not None and self._flyout_panel is self.resources_window:
            self.close_flyout(immediate=True)

        if hasattr(self, 'timeline_scrollbar'):
            if has_chart and hasattr(self, 'timeline'):
                self.timeline.update_scrollbar()
            else:
                self.timeline_scrollbar.setEnabled(False)
            self.timeline_scrollbar.update()
        
        self.combo_diff.setEnabled(has_chart)
        self.btn_play.setEnabled(has_chart)
        self.btn_tool_note.setEnabled(has_chart)
        self.btn_tool_brawl.setEnabled(has_chart)
        self.btn_tool_event.setEnabled(has_chart)
        self.btn_tool_custom.setEnabled(has_chart)
        
        self.btn_note_normal.setEnabled(has_chart)
        self.btn_note_spike.setEnabled(has_chart)
        self.btn_note_hold.setEnabled(has_chart)
        self.btn_note_screamer.setEnabled(has_chart)
        self.btn_note_spam.setEnabled(has_chart)
        self.btn_note_freestyle.setEnabled(has_chart)
        self.combo_note_style.setEnabled(has_chart)
        
        self.btn_brawl_hit.setEnabled(has_chart)
        self.btn_brawl_final.setEnabled(has_chart)
        self.btn_brawl_hold.setEnabled(has_chart)
        self.btn_brawl_hold_ko.setEnabled(has_chart)
        self.btn_brawl_spam.setEnabled(has_chart)
        self.btn_brawl_spam_ko.setEnabled(has_chart)
        self.combo_brawl_cop.setEnabled(has_chart)
        
        self.btn_event_flip.setEnabled(has_chart)
        self.btn_event_toggle.setEnabled(has_chart)
        self.btn_event_instant.setEnabled(has_chart)
        self.combo_custom_note.setEnabled(has_chart)
        self.combo_custom_type.setEnabled(has_chart)
        self.spin_grid.setEnabled(has_chart)
        self.btn_save.setEnabled(has_chart)
        self.btn_delete.setEnabled(has_chart and self.current_chart.created)
        self.btn_settings.setEnabled(True)
        self.combo_speed.setEnabled(has_chart)
        self.btn_bpm_match.setEnabled(has_chart)
        self.chk_metronome.setEnabled(has_chart)
        if hasattr(self.timeline, 'side_panel'):
            self.timeline.side_panel.set_available(has_chart)
        
        for name, widget in self.meta_widgets.items():
            if name == "AudioFilename":
                widget.setEnabled(has_chart)
            else:
                widget.setEnabled(has_chart)
        self.cover_label.setEnabled(has_chart)
        self.txt_star_name.setEnabled(has_chart)
        
        if hasattr(self, 'btn_add_bpm'):
            self.btn_add_bpm.setEnabled(has_chart)
            self.btn_del_bpm.setEnabled(has_chart)
            self.inp_bpm.setEnabled(has_chart)
            self.list_bpm.setEnabled(has_chart)
            self.timing_readout.setEnabled(has_chart)
            self.btn_tab_meta.setEnabled(has_chart)
            self.btn_tab_timing.setEnabled(has_chart)
        if hasattr(self, 'btn_resources'):
            self.btn_resources.setEnabled(has_chart)
        
        b = getattr(self, 'ui_brightness', 60)
        if b > 180:
            active_color = QColor("#000")
            inactive_color = QColor("#999")
        else:
            active_color = QColor("#EEE")
            inactive_color = QColor("#777")

        for i in range(self.combo_diff.count()):
            diff_name = self.combo_diff.itemText(i)
            if diff_name in self.beatmaps and self.beatmaps[diff_name].created:
                self.combo_diff.setItemData(i, active_color, Qt.ItemDataRole.ForegroundRole)
            else:
                self.combo_diff.setItemData(i, inactive_color, Qt.ItemDataRole.ForegroundRole)

        if hasattr(self, 'timing_readout'):
            self.timing_readout.update()
        timing_text_color = QColor("#171717" if b > 180 else "white")
        if hasattr(self, 'list_bpm'):
            for index in range(self.list_bpm.count()):
                timing_item = self.list_bpm.item(index)
                if timing_item.foreground().color() != timing_text_color:
                    timing_item.setForeground(timing_text_color)

        if getattr(self, 'start_screen', None) and self.start_screen.isVisible() and self.current_chart:
            self.btn_recent.setText("Close Project Select")
        else:
            if hasattr(self, 'btn_recent'):
                self.btn_recent.setText("Open Project Select")

    def setup_ui(self):
        central = QWidget()
        central.setObjectName("CentralWidget")
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        self.main_layout = main_layout

        left_panel = QWidget(central)
        left_layout = QVBoxLayout(left_panel)
        self.left_panel = left_panel
        self.left_layout = left_layout
        left_panel.setObjectName("LeftPanel")
        
        self.gb_proj = SidebarGroupBox()

        l_proj = QVBoxLayout()
        self.project_layout = l_proj
        l_proj.setContentsMargins(10, 5, 10, 10)
        lbl_proj_title = QLabel("Project")
        lbl_proj_title.setObjectName("ProjectTitle")
        
        proj_effect = FastDropShadowEffect(lbl_proj_title)
        proj_effect.setBlurRadius(8)
        proj_effect.setColor(QColor(0, 0, 0, 200))
        proj_effect.setOffset(0, 2)
        set_manual_shadow(lbl_proj_title, proj_effect)
        
        l_proj.addWidget(lbl_proj_title)
        btn_layout = QHBoxLayout()
        btn_layout.setContentsMargins(0, 0, 0, 0)
        btn_open = QPushButton("Open / Create")
        btn_open.setToolTip("Open one project folder or add multiple folders to Project Select")
        btn_open.clicked.connect(self.open_project)
        btn_open.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_layout.addWidget(btn_open)
        
        btn_export = QPushButton("Export")
        btn_export.setToolTip("Export project as .zip")
        btn_export.clicked.connect(self.export_project)
        btn_export.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_layout.addWidget(btn_export)
        
        l_proj.addLayout(btn_layout)
        
        self.btn_recent = QPushButton("Open Project Select")
        self.btn_recent.clicked.connect(self.open_recent_popup)
        self.btn_recent.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        l_proj.addWidget(self.btn_recent)

        self.lbl_path = ElidedPathLabel("No Folder Selected")
        self.lbl_path.setObjectName("PathLabel")
        l_proj.addWidget(self.lbl_path)
        self.combo_diff = QComboBox()
        self.combo_diff.setToolTip("Determines difficulty slot for current level")
        self.combo_diff.setView(SmoothListView(self.combo_diff))
        self.combo_diff.addItems(DIFFICULTIES)
        self.combo_diff.currentTextChanged.connect(self.change_difficulty)
        self.combo_diff.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lbl_diff_sel = QLabel("Select Difficulty:")
        lbl_diff_sel.setToolTip("Determines difficulty slot for current level")
        lbl_diff_sel.setObjectName("WhiteLabel")
        
        diff_sel_effect = FastDropShadowEffect(lbl_diff_sel)
        diff_sel_effect.setBlurRadius(8)
        diff_sel_effect.setColor(QColor(0, 0, 0, 200))
        diff_sel_effect.setOffset(0, 2)
        set_manual_shadow(lbl_diff_sel, diff_sel_effect)
        
        l_proj.addWidget(lbl_diff_sel)
        l_proj.addWidget(self.combo_diff)
        self.gb_proj.setLayout(l_proj)
        left_layout.addWidget(self.gb_proj)
        
        self.tab_buttons_layout = SidebarTabsLayout()
        self.tab_buttons_layout.setSpacing(2)
        self.tab_buttons_layout.setContentsMargins(12, 8, 12, 2)
        
        self.btn_tab_meta = SidebarTabButton("Metadata")
        self.btn_tab_meta.setCheckable(True)
        self.btn_tab_meta.setChecked(True)
        self.btn_tab_meta.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_tab_meta.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_tab_meta.clicked.connect(lambda: self.stack_meta_timing.setCurrentWidget(self.gb_meta) if not (getattr(self, 'start_screen', None) and self.start_screen.isVisible()) else None)

        self.btn_tab_timing = SidebarTabButton("Timing")
        self.btn_tab_timing.setCheckable(True)
        self.btn_tab_timing.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_tab_timing.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_tab_timing.clicked.connect(lambda: self.stack_meta_timing.setCurrentWidget(self.gb_timing) if not (getattr(self, 'start_screen', None) and self.start_screen.isVisible()) else None)
        
        self.sidebar_tab_group = QButtonGroup(central)
        self.sidebar_tab_group.addButton(self.btn_tab_meta)
        self.sidebar_tab_group.addButton(self.btn_tab_timing)
        self.sidebar_tab_group.setExclusive(True)
        
        self.tab_buttons_layout.addWidget(self.btn_tab_meta)
        self.tab_buttons_layout.addWidget(self.btn_tab_timing)
        
        self.gb_meta = SidebarGroupBox()
        self.gb_meta.setObjectName("MetadataGroup")

        self.form_meta = QFormLayout()
        self.form_meta.setContentsMargins(10, 5, 10, 10)
        self.lbl_meta_title = QLabel("Metadata")
        self.lbl_meta_title.setObjectName("MetadataTitle")
        
        meta_effect = FastDropShadowEffect(self.lbl_meta_title)
        meta_effect.setBlurRadius(8)
        meta_effect.setColor(QColor(0, 0, 0, 200))
        meta_effect.setOffset(0, 2)
        set_manual_shadow(self.lbl_meta_title, meta_effect)
        
        self.form_meta.addRow(self.lbl_meta_title)
        self.meta_widgets = {}
        
        fields = [
            ("Title", "text"), ("Artist", "text"), ("Charted By", "text"),
            ("BPM", "bpm_row"), ("Level", "int"),
            ("FlavorText", "text"), ("Attributes", "text")
        ]
        
        for name, ftype in fields:
            lbl = QLabel(name)
            lbl.setObjectName("WhiteLabel")
            
            field_effect = FastDropShadowEffect(lbl)
            field_effect.setBlurRadius(8)
            field_effect.setColor(QColor(0, 0, 0, 200))
            field_effect.setOffset(0, 2)
            set_manual_shadow(lbl, field_effect)
            
            if ftype == "text":
                w = NoMenuLineEdit()
                
                w.textChanged.connect(self.update_metadata_from_ui)
                w.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
                w.returnPressed.connect(lambda: self.timeline.setFocus())
                
                if name == "FlavorText":
                    w.setToolTip("Text that shows next to the song name in song list")
                    lbl.setToolTip("Text that shows next to the song name in song list")
                elif name == "Attributes":
                    w.setToolTip("An additional tag used by some community tools to identify types of charts for example charts with 4 key sections (4K), charts with motion warnings (MW), or joke charts (joke)")
                    lbl.setToolTip("An additional tag used by some community tools to identify types of charts for example charts with 4 key sections (4K), charts with motion warnings (MW), or joke charts (joke)")
                
                self.meta_widgets[name] = w
                self.form_meta.addRow(lbl, w)
            elif ftype == "int":
                w = CleanSpinBox()
                
                w.setRange(1, 100)
                w.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
                w.valueChanged.connect(self.update_metadata_from_ui)
                w.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
                
                if name == "Level":
                    w.setToolTip("Number level for current difficulty (1-25 in base game charts, but can be higher)")
                    lbl.setToolTip("Number level for current difficulty (1-25 in base game charts, but can be higher)")
                
                self.meta_widgets[name] = w
                self.form_meta.addRow(lbl, w)
            elif ftype == "bpm_row":
                row_widget = QWidget()
                self.bpm_row_widget = row_widget
                row_widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
                row_widget.setMinimumHeight(32)
                row_layout = QHBoxLayout(row_widget)
                row_layout.setContentsMargins(0, 0, 0, 0)
                row_layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)
                
                w = CleanDoubleSpinBox()
                w.setObjectName("NoShadow")
                
                bpm_field_effect = FastDropShadowEffect(w)
                bpm_field_effect.setBlurRadius(8)
                bpm_field_effect.setColor(QColor(0, 0, 0, 200))
                bpm_field_effect.setOffset(0, 2)
                set_manual_shadow(w, bpm_field_effect)
                w.setRange(1, 999)
                w.setSingleStep(1)
                w.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
                w.setReadOnly(True)
                w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                w.setMinimumWidth(1)
                w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                w.setObjectName("BPMDoubleSpinBox")
                w.wheelEvent = lambda e: e.ignore()
                
                self.btn_bpm_match = QPushButton("Match")
                self.btn_bpm_match.setObjectName("MatchButton")
                self.btn_bpm_match.setMinimumWidth(1)
                self.btn_bpm_match.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                self.btn_bpm_match.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                self.btn_bpm_match.clicked.connect(self.open_sync_menu)
            
                self.chk_metronome = QCheckBox("Metro")
                self.chk_metronome.setToolTip("Toggle Metronome")
                self.chk_metronome.setObjectName("WhiteLabel")
                metro_effect = FastDropShadowEffect(self.chk_metronome)
                metro_effect.setBlurRadius(8)
                metro_effect.setColor(QColor(0, 0, 0, 200))
                metro_effect.setOffset(0, 2)
                set_manual_shadow(self.chk_metronome, metro_effect)

                self.chk_metronome.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                self.chk_metronome.setMinimumWidth(1)
                self.chk_metronome.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                self.chk_metronome.stateChanged.connect(self.toggle_metronome)
                
                row_layout.addWidget(w, 1)
                row_layout.addWidget(self.btn_bpm_match, 1)
                row_layout.addWidget(self.chk_metronome, 1)
                
                self.meta_widgets[name] = w
                self.form_meta.addRow(lbl, row_widget)

        self.audio_label = FileDropLabel(
            "Drag song here",
            dialog_title="Select Song",
            file_filter="Audio Files (*.mp3 *.wav *.ogg *.flac *.opus *.m4a *.aac *.wma *.alac *.aiff *.aif);;All Files (*)",
        )
        self.audio_label.setToolTip("Audio file used by every difficulty in this project")
        self.audio_label.fileDropped.connect(self.handle_audio_drop)
        self.meta_widgets["AudioFilename"] = self.audio_label

        self.cover_label = FileDropLabel(
            "Drag cover here",
            dialog_title="Select Cover",
            file_filter="Image Files (*.png *.jpg *.jpeg *.webp *.bmp);;All Files (*)",
        )
        self.cover_label.setToolTip("Album art that will show up in game (converts to .png)")
        self.cover_label.fileDropped.connect(self.handle_cover_drop)

        self.video_label = FileDropLabel(
            "Drag video here (.mp4/.webm)",
            dialog_title="Select Video",
            file_filter="Video Files (*.mp4 *.webm);;All Files (*)",
        )
        self.video_label.setToolTip("Video file that will play on the playback stage (if video is shorter than song, it will show the last frame for the remainder of the song)")
        self.video_label.fileDropped.connect(self.handle_video_drop)

        self.txt_star_name = NoMenuLineEdit()
        self.txt_star_name.setToolTip("Custom name for this difficulty (changes “version” in file, can be anything)")
        self.txt_star_name.setPlaceholderText("Enter Custom Difficulty Name")
        self.txt_star_name.setStyleSheet(f"border-bottom: 3px solid {ACCENT_COLOR};")
        self.txt_star_name.textChanged.connect(self.update_metadata_from_ui)
        self.txt_star_name.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.txt_star_name.returnPressed.connect(lambda: self.timeline.setFocus())
        lbl_diff_name = QLabel("Difficulty\nName")
        lbl_diff_name.setToolTip("Custom name for this difficulty (changes “version” in file, can be anything)")
        lbl_diff_name.setObjectName("WhiteLabel")
        
        diff_effect = FastDropShadowEffect(lbl_diff_name)
        diff_effect.setBlurRadius(8)
        diff_effect.setColor(QColor(0, 0, 0, 200))
        diff_effect.setOffset(0, 2)
        set_manual_shadow(lbl_diff_name, diff_effect)
        
        self.form_meta.addRow(lbl_diff_name, self.txt_star_name)

        self.btn_resources = HoverButton("Open Resources")
        self.btn_resources.setToolTip("Audio file of your song; converts to .mp3 / Album art / Video background settings")
        self.btn_resources.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_resources.clicked.connect(self.open_resources_window)
        self.form_meta.addRow(self.btn_resources)

        self.resources_window = None
        
        self.gb_meta.setLayout(self.form_meta)
        self.gb_meta.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.gb_timing = SidebarGroupBox()
        self.gb_timing.setObjectName("TimingGroup")
        self.gb_timing.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

        self.timing_layout = QVBoxLayout()
        self.timing_layout.setContentsMargins(10, 5, 10, 10)
        
        self.lbl_timing_title = QLabel("Timing")
        self.lbl_timing_title.setObjectName("MetadataTitle")
        
        timing_effect = FastDropShadowEffect(self.lbl_timing_title)
        timing_effect.setBlurRadius(8)
        timing_effect.setColor(QColor(0, 0, 0, 200))
        timing_effect.setOffset(0, 2)
        set_manual_shadow(self.lbl_timing_title, timing_effect)
        
        self.timing_layout.addWidget(self.lbl_timing_title)
        
        self.timing_readout = TimingReadout()
        self.timing_readout.seekRequested.connect(self.seek_to_milliseconds)
        self.timing_layout.addWidget(self.timing_readout)
        
        self.list_bpm = TimingPointList()
        self.list_bpm.itemDelegate().timeEdited.connect(self.edit_bpm_time)
        self.list_bpm.setProperty("syncHoverOnScroll", True)
        self.list_bpm.setUniformItemSizes(True)
        self.list_bpm.setSpacing(3)
        self.update_timing_list_style()
        self.timing_layout.addWidget(self.list_bpm)
        
        bpm_btn_layout = QHBoxLayout()
        self.btn_add_bpm = QPushButton("Add BPM")
        self.btn_add_bpm.setToolTip("Add timing point at time selection (type BPM below)")
        self.btn_add_bpm.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_add_bpm.clicked.connect(self.add_bpm_point)
        self.btn_del_bpm = QPushButton("Delete BPM")
        self.btn_del_bpm.setToolTip("Delete selected timing point")
        self.btn_del_bpm.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_del_bpm.clicked.connect(self.delete_bpm_point)
        bpm_btn_layout.addWidget(self.btn_add_bpm)
        bpm_btn_layout.addWidget(self.btn_del_bpm)
        self.timing_layout.addLayout(bpm_btn_layout)
        
        self.list_bpm.itemClicked.connect(self.seek_to_bpm_point)
        
        self.inp_bpm = CleanDoubleSpinBox()
        self.inp_bpm.setRange(1, 999)
        self.inp_bpm.setValue(120.0)
        self.inp_bpm.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.inp_bpm.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.timing_layout.addWidget(self.inp_bpm)
        
        self.gb_timing.setLayout(self.timing_layout)
        
        self.stack_meta_timing = QStackedWidget()
        self.stack_meta_timing.setObjectName("MetaTimingStack")
        self.stack_meta_timing.setStyleSheet("QStackedWidget#MetaTimingStack { background: transparent; border: none; }")
        self.stack_meta_timing.addWidget(self.gb_meta)
        self.stack_meta_timing.addWidget(self.gb_timing)
        self._meta_timing_reveal_timer = QTimer(self)
        self._meta_timing_reveal_timer.setSingleShot(True)
        self._meta_timing_reveal_timer.timeout.connect(self.reveal_meta_timing_tab)
        self.stack_meta_timing.currentChanged.connect(self.on_meta_timing_tab_changed)
        self.tab_stack_widget = QWidget()
        self.tab_stack_widget.setObjectName("MetaTimingContainer")
        self.tab_stack_widget.setStyleSheet("QWidget#MetaTimingContainer { background: transparent; border: none; }")
        self.tab_stack_layout = QVBoxLayout(self.tab_stack_widget)
        self.tab_stack_layout.setContentsMargins(0, 0, 0, 0)
        self.tab_stack_layout.setSpacing(0)
        self.tab_stack_layout.addLayout(self.tab_buttons_layout)
        self.tab_stack_layout.addWidget(self.stack_meta_timing)
        left_layout.addWidget(self.tab_stack_widget)
        self.btn_tab_meta.raise_()
        self.btn_tab_timing.raise_()
        self.stack_meta_timing.raise_()
        
        self.stack_meta_timing.setCurrentWidget(self.gb_meta)
        QTimer.singleShot(0, self.raise_sidebar_tabs)

        self.btn_save = QPushButton("Save")
        self.btn_save.setToolTip("Save the current difficulty (Ctrl+S)")
        self.btn_save.clicked.connect(self.save_current)
        self.btn_save.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_save.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_save.setStyleSheet("""
            QPushButton {
                background-color: #50ab4f;
                font-weight: bold;
                color: white;
                border-bottom: 3px solid #3d8a3c;
            }
            QPushButton:hover {
                background-color: #65c064;
                border-bottom-color: #3d8a3c;
            }
            QPushButton:pressed {
                background-color: #3d8a3c;
                border-bottom: 0px solid transparent;
                border-top: 3px solid transparent;
                padding-top: 9px;
                margin-bottom: 0px;
            }
        """)
        
        self.btn_delete = QPushButton("Delete")
        self.btn_delete.setToolTip("Delete the current difficulty")
        self.btn_delete.clicked.connect(self.delete_current_difficulty)
        self.btn_delete.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_delete.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_delete.setStyleSheet("""
            QPushButton {
                background-color: #b5505a;
                font-weight: bold;
                color: white;
                border-bottom: 3px solid #8f3f47;
            }
            QPushButton:hover {
                background-color: #ca6570;
                border-bottom-color: #8f3f47;
            }
            QPushButton:pressed {
                background-color: #8f3f47;
                border-bottom: 0px solid transparent;
                border-top: 3px solid transparent;
                padding-top: 9px;
                margin-bottom: 0px;
            }
        """)
        
        current_chart_ops_layout = QHBoxLayout()
        current_chart_ops_layout.addWidget(self.btn_save)
        current_chart_ops_layout.addWidget(self.btn_delete)
        left_layout.addLayout(current_chart_ops_layout)
        
        QApplication.instance().installEventFilter(self)
        
        self.btn_settings = QPushButton("Open Settings")
        self.btn_settings.clicked.connect(self.open_settings)
        self.btn_settings.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        left_layout.addWidget(self.btn_settings)
        
        self.sidebar_vis = SidebarVisualizer()
        self.sidebar_vis_viewport = SidebarVisualizerViewport(self.sidebar_vis, left_panel)
        self.sidebar_vis.set_visible_based_on_height(self.height())
        left_layout.addWidget(self.sidebar_vis_viewport, 1)

        right_panel = QWidget(central)
        right_panel.setObjectName("RightPanel")
        right_layout = QVBoxLayout(right_panel)
        self.right_panel = right_panel
        self.right_layout = right_layout

        toolbar = QHBoxLayout()
        self.toolbar_layout = toolbar
        self.btn_play = QPushButton("Play / Pause")
        self.btn_play.setToolTip("Why are you looking at this tooltip? You know what this does.")
        self.btn_play.clicked.connect(self.toggle_play)
        self.btn_play.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        play_container = QWidget()
        self.play_container = play_container
        play_container.setObjectName("PlaybackControlContainer")
        play_layout = QVBoxLayout(play_container)
        play_layout.setContentsMargins(0, 0, 0, 0)
        play_layout.setSpacing(0)
        play_layout.addWidget(self.btn_play)
        self.timeline_time_label = QLabel("0:00 / 0:00")
        self.timeline_time_label.setObjectName("WhiteLabel")
        self.timeline_time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.timeline_time_label.setMinimumHeight(16)
        self.timeline_time_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        play_layout.addWidget(self.timeline_time_label)
        toolbar.addWidget(play_container)
        toolbar.addSpacing(20)
        self.play_toolbar_spacer = toolbar.itemAt(toolbar.count() - 1).spacerItem()
        
        tool_group_widget = QWidget()
        self.tool_group_widget = tool_group_widget
        tool_group_widget.setObjectName("ToolTypeContainer")
        tool_group_layout = QVBoxLayout(tool_group_widget)
        tool_group_layout.setContentsMargins(0, 0, 0, 0)
        tool_group_layout.setSpacing(2)
        
        tool_type_layout = QHBoxLayout()
        tool_type_layout.setSpacing(2)
        tool_type_layout.setContentsMargins(0, 0, 0, 0)
        
        self.btn_tool_note = QPushButton("Note")
        self.btn_tool_note.setToolTip("Contains all standard notes")
        self.btn_tool_note.setCheckable(True)
        self.btn_tool_note.setChecked(True)
        self.btn_tool_note.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_tool_note.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_tool_note.clicked.connect(lambda: self.change_tool_type("note"))
        
        self.btn_tool_brawl = QPushButton("Brawl")
        self.btn_tool_brawl.setToolTip("Contains all cop notes")
        self.btn_tool_brawl.setCheckable(True)
        self.btn_tool_brawl.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_tool_brawl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_tool_brawl.clicked.connect(lambda: self.change_tool_type("brawl"))
        
        self.btn_tool_event = QPushButton("Event")
        self.btn_tool_event.setToolTip("Contains all camera triggers")
        self.btn_tool_event.setCheckable(True)
        self.btn_tool_event.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_tool_event.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_tool_event.clicked.connect(lambda: self.change_tool_type("event"))

        self.btn_tool_custom = QPushButton("Custom")
        self.btn_tool_custom.setToolTip("Contains custom notes")
        self.btn_tool_custom.setCheckable(True)
        self.btn_tool_custom.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_tool_custom.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_tool_custom.clicked.connect(lambda: self.change_tool_type("custom"))
        self.btn_tool_custom.hide()
        
        tool_type_layout.addWidget(self.btn_tool_note)
        tool_type_layout.addWidget(self.btn_tool_brawl)
        tool_type_layout.addWidget(self.btn_tool_event)
        tool_type_layout.addWidget(self.btn_tool_custom)
        tool_group_layout.addLayout(tool_type_layout)
        
        self.tool_stack = QStackedWidget()
        self.tool_stack.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.tool_stack.setMinimumWidth(1)
        tool_group_layout.addWidget(self.tool_stack)
        
        self.note_type_container = QWidget()
        self.note_type_container.setObjectName("NoteTypeContainer")
        note_type_layout = QHBoxLayout(self.note_type_container)
        note_type_layout.setContentsMargins(0, 0, 0, 0)
        note_type_layout.setSpacing(2)
        
        self.btn_note_normal = QPushButton("Normal")
        self.btn_note_normal.setToolTip("Basic single-hit note")
        self.btn_note_normal.setCheckable(True)
        self.btn_note_normal.setChecked(True)
        self.btn_note_normal.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_note_normal.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_note_normal.clicked.connect(lambda: self.change_note_type("normal"))
        
        self.btn_note_spike = QPushButton("Spike")
        self.btn_note_spike.setToolTip("Enter opposite lane to dodge")
        self.btn_note_spike.setCheckable(True)
        self.btn_note_spike.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_note_spike.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_note_spike.clicked.connect(lambda: self.change_note_type("spike"))
        
        self.btn_note_hold = QPushButton("Hold")
        self.btn_note_hold.setToolTip("Hit to initiate hold, release at the end")
        self.btn_note_hold.setCheckable(True)
        self.btn_note_hold.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_note_hold.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_note_hold.clicked.connect(lambda: self.change_note_type("hold"))
        
        self.btn_note_screamer = QPushButton("Double")
        self.btn_note_screamer.setToolTip("Hit once at start, then again in the opposite lane at the end")
        self.btn_note_screamer.setCheckable(True)
        self.btn_note_screamer.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_note_screamer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_note_screamer.clicked.connect(lambda: self.change_note_type("screamer"))
        
        self.btn_note_spam = QPushButton("Spam")
        self.btn_note_spam.setToolTip("Mash note. Hit as much as you want - only the first hit counts")
        self.btn_note_spam.setCheckable(True)
        self.btn_note_spam.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_note_spam.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_note_spam.clicked.connect(lambda: self.change_note_type("spam"))

        self.btn_note_freestyle = QPushButton("Freestyle")
        self.btn_note_freestyle.setToolTip("Hit with any button. Multiple freestyle notes in a row with no other notes between will create subnotes grouped to the original note")
        self.btn_note_freestyle.setCheckable(True)
        self.btn_note_freestyle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_note_freestyle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_note_freestyle.clicked.connect(lambda: self.change_note_type("freestyle"))
        
        self.combo_note_style = QComboBox()
        self.combo_note_style.setToolTip("Note Modifier:\nNormal: Notes will appear normally\nHide: Normal notes disappear shortly before the judgement line; hold notes have no timing circle\nFly In: Notes will fly in from the top and bottom of the screen (NOISZ notes)")
        self.combo_note_style.setView(SmoothListView(self.combo_note_style))
        self.combo_note_style.addItems(["Normal", "Hide", "Fly In"])
        self.combo_note_style.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.combo_note_style.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.combo_note_style.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.combo_note_style.setMinimumWidth(90)
        
        note_button_group = QButtonGroup(self.note_type_container)
        note_button_group.addButton(self.btn_note_normal)
        note_button_group.addButton(self.btn_note_spike)
        note_button_group.addButton(self.btn_note_hold)
        note_button_group.addButton(self.btn_note_screamer)
        note_button_group.addButton(self.btn_note_spam)
        note_button_group.addButton(self.btn_note_freestyle)
        note_button_group.setExclusive(True)
        
        note_type_layout.addWidget(self.btn_note_normal)
        note_type_layout.addWidget(self.btn_note_spike)
        note_type_layout.addWidget(self.btn_note_hold)
        note_type_layout.addWidget(self.btn_note_screamer)
        note_type_layout.addWidget(self.btn_note_spam)
        note_type_layout.addWidget(self.btn_note_freestyle)
        note_type_layout.addWidget(self.combo_note_style)
        
        self.tool_stack.addWidget(self.note_type_container)
        
        self.brawl_type_container = QWidget()
        self.brawl_type_container.setObjectName("BrawlTypeContainer")
        brawl_type_layout = QHBoxLayout(self.brawl_type_container)
        brawl_type_layout.setContentsMargins(0, 0, 0, 0)
        brawl_type_layout.setSpacing(0)
        
        self.btn_brawl_hit = QPushButton("Hit")
        self.btn_brawl_hit.setToolTip("The cop equivalent of a “Normal” note")
        self.btn_brawl_hit.setCheckable(True)
        self.btn_brawl_hit.setChecked(True)
        self.btn_brawl_hit.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_brawl_hit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_brawl_hit.setMinimumWidth(1)
        self.btn_brawl_hit.clicked.connect(lambda: self.change_brawl_type("hit"))
        
        self.btn_brawl_final = QPushButton("Knockout")
        self.btn_brawl_final.setToolTip("Removes the cop and plays its knockout animation, is the equivalent of a “Normal” note")
        self.btn_brawl_final.setCheckable(True)
        self.btn_brawl_final.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_brawl_final.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_brawl_final.setMinimumWidth(1)
        self.btn_brawl_final.clicked.connect(lambda: self.change_brawl_type("final"))

        self.btn_brawl_hold = QPushButton("Hold")
        self.btn_brawl_hold.setToolTip("The cop equivalent of a “Hold” note")
        self.btn_brawl_hold.setCheckable(True)
        self.btn_brawl_hold.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_brawl_hold.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_brawl_hold.setMinimumWidth(1)
        self.btn_brawl_hold.clicked.connect(lambda: self.change_brawl_type("hold"))

        self.btn_brawl_hold_ko = QPushButton("Hold Knockout")
        self.btn_brawl_hold_ko.setToolTip("Removes the cop and plays its knockout animation, is the equivalent of a “Hold” note")
        self.btn_brawl_hold_ko.setCheckable(True)
        self.btn_brawl_hold_ko.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_brawl_hold_ko.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_brawl_hold_ko.setMinimumWidth(1)
        self.btn_brawl_hold_ko.clicked.connect(lambda: self.change_brawl_type("hold_knockout"))

        self.btn_brawl_spam = QPushButton("Spam")
        self.btn_brawl_spam.setToolTip("The cop equivalent of a “Spam” note, can only be placed in the bottom lane")
        self.btn_brawl_spam.setCheckable(True)
        self.btn_brawl_spam.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_brawl_spam.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_brawl_spam.setMinimumWidth(1)
        self.btn_brawl_spam.clicked.connect(lambda: self.change_brawl_type("spam"))

        self.btn_brawl_spam_ko = QPushButton("Spam Knockout")
        self.btn_brawl_spam_ko.setToolTip("Removes the cop and plays its knockout animation, is the equivalent of a “Spam” note, can only be placed in the bottom lane")
        self.btn_brawl_spam_ko.setCheckable(True)
        self.btn_brawl_spam_ko.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_brawl_spam_ko.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_brawl_spam_ko.setMinimumWidth(1)
        self.btn_brawl_spam_ko.clicked.connect(lambda: self.change_brawl_type("spam_knockout"))

        self.combo_brawl_cop = QComboBox()
        self.combo_brawl_cop.setToolTip("Changes which cop object the notes are to be played on. Up to 4 can be in play at a single time")
        self.combo_brawl_cop.setView(SmoothListView(self.combo_brawl_cop))
        self.combo_brawl_cop.addItems(["Cop 1", "Cop 2", "Cop 3", "Cop 4"])
        self.combo_brawl_cop.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.combo_brawl_cop.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.combo_brawl_cop.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.combo_brawl_cop.setMinimumWidth(90)
        self.combo_brawl_cop.currentIndexChanged.connect(self.change_brawl_cop)
        self.brawl_cop_index = 1
        
        brawl_button_group = QButtonGroup(self.brawl_type_container)
        brawl_button_group.addButton(self.btn_brawl_hit)
        brawl_button_group.addButton(self.btn_brawl_final)
        brawl_button_group.addButton(self.btn_brawl_hold)
        brawl_button_group.addButton(self.btn_brawl_hold_ko)
        brawl_button_group.addButton(self.btn_brawl_spam)
        brawl_button_group.addButton(self.btn_brawl_spam_ko)
        brawl_button_group.setExclusive(True)
        
        brawl_type_layout.addWidget(self.btn_brawl_hit)
        brawl_type_layout.addWidget(self.btn_brawl_final)
        brawl_type_layout.addWidget(self.btn_brawl_hold)
        brawl_type_layout.addWidget(self.btn_brawl_hold_ko)
        brawl_type_layout.addWidget(self.btn_brawl_spam)
        brawl_type_layout.addWidget(self.btn_brawl_spam_ko)
        brawl_type_layout.addWidget(self.combo_brawl_cop)
        
        self.tool_stack.addWidget(self.brawl_type_container)

        self.event_type_container = QWidget()
        self.event_type_container.setObjectName("EventTypeContainer")
        event_type_layout = QHBoxLayout(self.event_type_container)
        event_type_layout.setContentsMargins(0, 0, 0, 0)
        event_type_layout.setSpacing(0)
        
        self.btn_event_flip = QPushButton("Flip")
        self.btn_event_flip.setToolTip("Change direction notes appear from (only affects freestyles in Center mode)")
        self.btn_event_flip.setCheckable(True)
        self.btn_event_flip.setChecked(True)
        self.btn_event_flip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_event_flip.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_event_flip.clicked.connect(lambda: self.change_event_type("flip"))
        
        self.btn_event_toggle = QPushButton("ToggleCenter")
        self.btn_event_toggle.setToolTip("Toggles camera viewing both sides or only left/right")
        self.btn_event_toggle.setCheckable(True)
        self.btn_event_toggle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_event_toggle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_event_toggle.clicked.connect(lambda: self.change_event_type("toggle_center"))

        self.btn_event_instant = QPushButton("InstantFlip")
        self.btn_event_instant.setToolTip("Same as Flip, but without anticipation")
        self.btn_event_instant.setCheckable(True)
        self.btn_event_instant.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_event_instant.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_event_instant.clicked.connect(lambda: self.change_event_type("instant_flip"))

        event_button_group = QButtonGroup(self.event_type_container)
        event_button_group.addButton(self.btn_event_flip)
        event_button_group.addButton(self.btn_event_toggle)
        event_button_group.addButton(self.btn_event_instant)
        event_button_group.setExclusive(True)
        
        event_type_layout.addWidget(self.btn_event_flip)
        event_type_layout.addWidget(self.btn_event_toggle)
        event_type_layout.addWidget(self.btn_event_instant)
        
        self.tool_stack.addWidget(self.event_type_container)

        self.custom_type_container = QWidget()
        self.custom_type_container.setObjectName("CustomTypeContainer")
        self.custom_type_layout = QHBoxLayout(self.custom_type_container)
        self.custom_type_layout.setContentsMargins(0, 0, 0, 0)
        self.custom_type_layout.setSpacing(2)
        self.combo_custom_note = AllCustomNotesComboBox()
        self.combo_custom_note.setView(SmoothListView(self.combo_custom_note))
        self.combo_custom_note.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.combo_custom_note.currentIndexChanged.connect(self.change_custom_note)
        self.custom_note_buttons = []
        self.custom_note_button_group = QButtonGroup(self.custom_type_container)
        self.custom_note_button_group.setExclusive(True)
        self._updating_custom_note_buttons = False
        self.combo_custom_type = QComboBox()
        self.combo_custom_type.setView(SmoothListView(self.combo_custom_type))
        self.combo_custom_type.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.combo_custom_type.currentIndexChanged.connect(self.change_custom_type)
        self.custom_type_layout.addWidget(self.combo_custom_note)
        self.custom_type_layout.addWidget(self.combo_custom_type)
        self.tool_stack.addWidget(self.custom_type_container)
        self.tool_row_exit_overlay = ToolRowExitOverlay(self.tool_stack)
        
        toolbar.addWidget(tool_group_widget, 1) 
        toolbar.addStretch() 
        
        lbl_speed = QLabel("Speed:")
        lbl_speed.setToolTip("Chart playback speed")
        lbl_speed.setObjectName("WhiteLabel")
        
        speed_effect = FastDropShadowEffect(lbl_speed)
        speed_effect.setBlurRadius(8)
        speed_effect.setColor(QColor(0, 0, 0, 200))
        speed_effect.setOffset(0, 2)
        set_manual_shadow(lbl_speed, speed_effect)
        
        toolbar.addWidget(lbl_speed)
        self.combo_speed = QComboBox()
        self.combo_speed.setToolTip("Chart playback speed")
        self.combo_speed.setView(SmoothListView(self.combo_speed))
        self.combo_speed.addItems(["0.25x", "0.5x", "0.75x", "1.0x", "1.25x", "1.5x", "2.0x"])
        self.combo_speed.setCurrentText("1.0x")
        self.combo_speed.currentTextChanged.connect(self.change_speed)
        self.combo_speed.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.combo_speed.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.combo_speed.setMinimumWidth(70)
        self.combo_speed.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        toolbar.addWidget(self.combo_speed)

        lbl_grid = QLabel("Grid:")
        lbl_grid.setToolTip("How many snap points per bar of music, this works like a time signature")
        lbl_grid.setObjectName("WhiteLabel")
        
        grid_effect = FastDropShadowEffect(lbl_grid)
        grid_effect.setBlurRadius(8)
        grid_effect.setColor(QColor(0, 0, 0, 200))
        grid_effect.setOffset(0, 2)
        set_manual_shadow(lbl_grid, grid_effect)
        
        toolbar.addWidget(lbl_grid)
        self.spin_grid = CleanSpinBox()
        self.spin_grid.setToolTip("How many snap points per bar of music, this works like a time signature")
        self.spin_grid.setRange(1, 64)
        self.spin_grid.setValue(4)
        self.spin_grid.setFixedWidth(60)
        self.spin_grid.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.spin_grid.valueChanged.connect(self.change_grid)
        self.spin_grid.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        toolbar.addWidget(self.spin_grid)
        
        right_layout.addLayout(toolbar)
        
        self.timeline_scrollbar = BeatmapOverviewScrollBar(Qt.Orientation.Horizontal)
        self.timeline_scrollbar.setEnabled(False)
        self.timeline_scrollbar.valueChanged.connect(self.on_scrollbar_changed)
        self.timeline_scrollbar.wheelScrolled.connect(self.on_overview_wheel)
        self.timeline_scrollbar.sliderReleased.connect(self.finalize_video_scroll_seek)
        right_layout.addWidget(self.timeline_scrollbar)
        
        self.timeline_container = QWidget()
        self.timeline_container.setObjectName("TimelineContainer")
        self.timeline_container.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.timeline_stack = QStackedLayout(self.timeline_container)
        self.timeline_stack.setContentsMargins(0, 0, 0, 0)
        self.timeline_stack.setStackingMode(QStackedLayout.StackingMode.StackAll)

        self.timeline = TimelineWidget(self)
        self.timeline.set_scrollbar(self.timeline_scrollbar)
        self.timeline.installEventFilter(self)
        self.timeline_stack.addWidget(self.timeline)

        self.project_select_backdrop = ProjectSelectBackdrop(self)
        self.timeline_stack.addWidget(self.project_select_backdrop)

        self.start_screen = StartScreen(self)
        self.timeline_stack.addWidget(self.start_screen)
        self.timeline_stack.setCurrentWidget(self.start_screen)
        self.project_select_backdrop.raise_()
        self.start_screen.raise_()
        self.timeline_container.installEventFilter(self)
        self._flyout_panel = None
        self._flyout_width = 0
        self._flyout_animation_active = False
        self._flyout_animation_elapsed = 0.0
        self._flyout_animation_last_tick = 0.0
        self._flyout_animation_from = 0.0
        self._flyout_animation_to = 0.0
        self._flyout_animation_duration = 0.24
        self._flyout_progress = 0.0
        self._flyout_accept = False
        self._flyout_closing = False
        self._flyout_reveal_started = False
        self._flyout_next = None
        right_layout.addWidget(self.timeline_container)
        
        main_layout.addWidget(left_panel)
        main_layout.addWidget(right_panel)
        self._compact_scale_layouts = (
            self.tab_buttons_layout,
            tool_group_layout,
            tool_type_layout,
            note_type_layout,
            brawl_type_layout,
            event_type_layout,
            self.custom_type_layout,
        )
        self._toolbar_buttons = (
            self.btn_tool_note,
            self.btn_tool_brawl,
            self.btn_tool_event,
            self.btn_tool_custom,
            self.btn_note_normal,
            self.btn_note_spike,
            self.btn_note_hold,
            self.btn_note_screamer,
            self.btn_note_spam,
            self.btn_note_freestyle,
            self.btn_brawl_hit,
            self.btn_brawl_final,
            self.btn_brawl_hold,
            self.btn_brawl_hold_ko,
            self.btn_brawl_spam,
            self.btn_brawl_spam_ko,
            self.btn_event_flip,
            self.btn_event_toggle,
            self.btn_event_instant,
        )
        sidebar_lines = [
            widget for widget in self.left_panel.findChildren(QLineEdit)
            if not isinstance(widget.parentWidget(), QAbstractSpinBox)
        ]
        self._sidebar_scale_controls = tuple(
            self.left_panel.findChildren(QPushButton)
            + self.left_panel.findChildren(QComboBox)
            + sidebar_lines
            + self.left_panel.findChildren(QSpinBox)
            + self.left_panel.findChildren(QDoubleSpinBox)
        )
        self._toolbar_scale_controls = self._toolbar_buttons + (
            self.btn_play,
            self.combo_note_style,
            self.combo_brawl_cop,
            self.combo_custom_note,
            self.combo_custom_type,
            self.combo_speed,
            self.spin_grid,
        )
        self._inline_scale_widgets = (
            self.btn_save,
            self.btn_delete,
        )
        self.apply_global_scale_geometry()
        self.update_star_visibility()
        apply_shadows_to_container(self)

    def eventFilter(self, obj, event):
        if sip.isdeleted(self) or sip.isdeleted(obj):
            return False
        event_type = event.type()
        if getattr(self, '_project_export_active', False) and event_type in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            return False
        if event_type == QEvent.Type.KeyPress and isinstance(obj, QWidget) and obj.window() is self and not event.isAutoRepeat():
            focus_widget = QApplication.focusWidget()
            if not isinstance(focus_widget, (KeybindButton, QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, CleanSpinBox, CleanDoubleSpinBox)):
                keybinds = getattr(self, 'current_keybinds', DEFAULT_KEYBINDS)
                binding = keybinds.get("toggle_settings", "None")
                parts = parse_keybind(binding)
                pressed_keys = getattr(self, 'pressed_keys', set()) | (getattr(self.timeline, 'pressed_keys', set()) if hasattr(self, 'timeline') else set())
                if parts and event.key() == get_key(parts[-1]) and check_keybind_match_exact(binding, event.key(), event.modifiers(), pressed_keys):
                    if not getattr(self, 'start_screen', None) or not self.start_screen.isVisible():
                        self.open_settings()
                        event.accept()
                        return True
                binding = keybinds.get("create_bookmark", DEFAULT_KEYBINDS["create_bookmark"])
                parts = parse_keybind(binding)
                if parts and event.key() == get_key(parts[-1]) and check_keybind_match_exact(binding, event.key(), event.modifiers(), pressed_keys):
                    if self.current_chart and not self.start_screen.isVisible() and self._flyout_panel is None:
                        self.timeline.create_bookmark()
                        event.accept()
                        return True
        if event_type == QEvent.Type.ContextMenu and isinstance(obj, QScrollBar):
            event.accept()
            return True
        if event_type == QEvent.Type.Resize:
            if obj is getattr(self, 'timeline_container', None) or obj is getattr(self, 'timeline', None):
                self.position_flyout()
            elif obj is getattr(self, 'custom_type_container', None):
                self.update_custom_note_button_visibility(event.size().width())
        elif event_type in (
            QEvent.Type.ApplicationDeactivate,
            QEvent.Type.WindowDeactivate,
        ):
            self.clear_pressed_input_state()
        elif event_type in (QEvent.Type.MouseMove, QEvent.Type.Wheel):
            presenter = getattr(self, 'project_select_presenter', None)
            if (
                presenter is not None and presenter.isVisible() and presenter.isValid()
                and (obj is self.windowHandle() or isinstance(obj, QWidget) and obj.window() is self)
            ):
                if event_type == QEvent.Type.Wheel:
                    if not self.start_screen.list_widget.is_scrolling():
                        presenter.update()
                else:
                    now = time.perf_counter()
                    if now >= self._project_select_pointer_deadline:
                        presenter.update()
                    self._project_select_pointer_deadline = now + 0.15
        elif event_type == QEvent.Type.MouseButtonPress:
            focus_widget = QApplication.focusWidget()
            if focus_widget and isinstance(focus_widget, (QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, CleanSpinBox, CleanDoubleSpinBox)):
                should_clear = True
                if focus_widget == obj:
                    should_clear = False
                elif isinstance(obj, QWidget) and (
                    focus_widget.isAncestorOf(obj) or obj.isAncestorOf(focus_widget)
                ):
                    should_clear = False
                
                if should_clear:
                    focus_widget.clearFocus()
                    if sip.isdeleted(self) or sip.isdeleted(obj):
                        return True

            if obj.property("defer_scroll_control_click"):
                pass
            elif isinstance(obj, QPushButton):
                if obj is self.btn_play or obj.property("is_custom_sound_btn"):
                    pass 
                else:
                    with OutputSuppressor():
                        self.play_ui_sound('UI Click', self.get_pan_for_widget(obj))
            elif isinstance(obj, QComboBox):
                 was_open = obj.view().isVisible() if obj.view() else False
                 if not was_open:
                      with OutputSuppressor():
                          self.play_ui_sound('UI Click', self.get_pan_for_widget(obj))
            elif isinstance(obj, QSlider):
                  self.last_slider_val[id(obj)] = obj.value()
                     
        elif event_type == QEvent.Type.Enter:
             if isinstance(obj, QComboBox):
                  v = obj.view()
                  if v and not v.property("click_connected"):
                       v.setProperty("click_connected", True)
                       v.pressed.connect(lambda _: self.play_ui_sound_suppressed('UI Click', self.get_pan_for_widget(obj)))

        elif event_type == QEvent.Type.MouseButtonRelease:
            if obj.property("defer_scroll_control_click"):
                pass
            elif isinstance(obj, QCheckBox) and obj.isEnabled():
                was_checked = obj.isChecked()
                def check_toggle(o=obj, old=was_checked):
                    try:
                        if o.isChecked() != old:
                            if o.isChecked():
                                 with OutputSuppressor():
                                     self.play_ui_sound('UI Tick On', self.get_pan_for_widget(o))
                            else:
                                 with OutputSuppressor():
                                     self.play_ui_sound('UI Tick Off', self.get_pan_for_widget(o))
                    except: pass
                QTimer.singleShot(0, check_toggle)
            elif isinstance(obj, QSlider):
                  self.last_slider_val.pop(id(obj), None)
            elif isinstance(obj, QComboBox):
                 is_open = obj.view().isVisible() if obj.view() else False
                 if not is_open:
                      with OutputSuppressor():
                          self.play_ui_sound('UI Click', self.get_pan_for_widget(obj))
                     
        elif event_type == QEvent.Type.FocusIn:
            if isinstance(obj, QLineEdit) or isinstance(obj, QSpinBox) or isinstance(obj, QDoubleSpinBox):
                 with OutputSuppressor():
                     self.play_ui_sound('UI Text', self.get_pan_for_widget(obj))
                 
        elif event_type == QEvent.Type.Wheel:
            if isinstance(obj, (QComboBox, QSpinBox, QDoubleSpinBox, CleanSpinBox, CleanDoubleSpinBox)):
                 if isinstance(obj, (IgnoreWheelComboBox, IgnoreWheelSlider)):
                     return False
                 with OutputSuppressor():
                     self.play_ui_sound('UI Scroll', self.get_pan_for_widget(obj))
        
        elif event_type == QEvent.Type.MouseMove:
             if isinstance(obj, QSlider) and obj.isSliderDown():
                  if obj.property("skip_global_sound"):
                      return False
                      
                  last = self.last_slider_val.get(id(obj), obj.value())
                  curr = obj.value()
                  step_thresh = max(1, (obj.maximum() - obj.minimum()) // 30)
                  if abs(curr - last) >= step_thresh:
                       current_time = time.time()
                       if current_time - self.last_global_slider_sound_time > 0.03:
                           val_range = obj.maximum() - obj.minimum()
                           if val_range > 0:
                               ratio = (curr - obj.minimum()) / float(val_range)
                           else:
                               ratio = 0.5
                           i = int(round((ratio - 0.5) * 48))
                           i = max(-24, min(24, i))
                           sound_name = f"UI Scroll P{i}" if i != 0 and f"UI Scroll P{i}" in self.sounds else 'UI Scroll'
                           with OutputSuppressor():
                               self.play_ui_sound(sound_name, self.get_pan_for_widget(obj))
                           self.last_global_slider_sound_time = current_time
                           self.last_slider_val[id(obj)] = curr
        
        elif event_type == QEvent.Type.KeyPress:
             if isinstance(obj, QLineEdit):
                  ke = event
                  if ke.key() == Qt.Key.Key_Return or ke.key() == Qt.Key.Key_Enter:
                       with OutputSuppressor():
                           self.play_ui_sound('UI Tick On', self.get_pan_for_widget(obj))
             
             kb = getattr(self, 'current_keybinds', DEFAULT_KEYBINDS)
             pk = getattr(self, 'pressed_keys', set())
             if check_keybind_match_exact(kb.get("switch_meta_timing", "Tab"), event.key(), event.modifiers(), pk) and not event.isAutoRepeat():
                  if getattr(self, 'start_screen', None) and self.start_screen.isVisible():
                      return True
                  focus_widget = QApplication.focusWidget()
                  if not isinstance(focus_widget, (QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, CleanSpinBox, CleanDoubleSpinBox)):
                      current = self.stack_meta_timing.currentWidget()
                      if current == self.gb_meta:
                          self.play_ui_sound_suppressed('UI Click', self.get_pan_for_widget(self.btn_tab_timing))
                          self.btn_tab_timing.animateClick()
                          self.stack_meta_timing.setCurrentWidget(self.gb_timing)
                          self.btn_tab_timing.setChecked(True)
                      else:
                          self.play_ui_sound_suppressed('UI Click', self.get_pan_for_widget(self.btn_tab_meta))
                          self.btn_tab_meta.animateClick()
                          self.stack_meta_timing.setCurrentWidget(self.gb_meta)
                          self.btn_tab_meta.setChecked(True)
                      return True
                 
        return False

    def calculate_pan_relative(self, local_x):
        if not self.enable_3d_sound: return 0.0
        try:
            if hasattr(self, 'timeline'):
                tl_width = self.timeline.width()
                if tl_width > 0:
                     center = tl_width / 2
                     diff = local_x - center
                     ratio = diff / (tl_width / 1.5)
                     return max(-0.7, min(0.7, ratio))
        except:
             pass
        return 0.0

    def calculate_pan(self, global_x):
         if hasattr(self, 'timeline'):
              try:
                   tl_global_x = self.timeline.mapToGlobal(QPoint(0,0)).x()
                   local_x = global_x - tl_global_x
                   return self.calculate_pan_relative(local_x)
              except: pass
         return 0.0

    def get_pan_for_widget(self, widget):
         try:
             global_pos = widget.mapToGlobal(QPoint(0, 0))
             center_x = global_pos.x() + widget.width() / 2
             return self.calculate_pan(center_x)
         except:
             pass
         return 0.0

    def play_ui_sound_suppressed(self, name, pan=0.0):
         with OutputSuppressor():
             self.play_ui_sound(name, pan)

    def play_ui_sound(self, name, pan=0.0):
         if not self.enable_3d_sound: pan = 0.0
         key = SOUND_FILES_MAP.get(name)
         if key and key in self.sounds:
             try:
                 with OutputSuppressor():
                    s = self.sounds[key]
                    ui_vol = self.get_effective_ui_volume()
                    try: s.set_volume(ui_vol)
                    except: pass
                    channel = s.play()
                    if channel:
                        left_vol = 1.0 - max(0.0, pan)
                        right_vol = 1.0 + min(0.0, pan)
                        channel.set_volume(left_vol * ui_vol, right_vol * ui_vol)
             except: pass

    def play_toast_enter_sound(self):
         variants = getattr(self, "toast_enter_sound_variants", ())
         self.play_ui_sound(random.choice(variants) if variants else "UI Toast Enter")

    def play_toast_exit_sound(self):
         variants = getattr(self, "toast_exit_sound_variants", ())
         self.play_ui_sound(random.choice(variants) if variants else "UI Toast Exit")

    def play_project_cover_enter_sound(self):
         variants = getattr(self, "project_cover_enter_sound_variants", ())
         self.play_ui_sound(random.choice(variants) if variants else "UI Cover Enter")

    def ensure_game_path(self):
        initialize_editor_storage()
        self.lbl_path.setText("No project loaded")
        self.setup_custom_maps_path()
        self.load_game_config()

        bg_target = self.resource_directory / "bg.png"
        if self.current_background and self.current_background != "None":
            bg_src = self.resource_directory / "backgrounds" / self.current_background
            if bg_src.exists():
                 try: apply_bg_image_with_blur(str(bg_src), str(bg_target), getattr(self, 'background_blur', 0))
                 except Exception as e: print("bg err", e)
        elif self.current_background == "None":
             if bg_target.exists():
                 try: os.remove(bg_target)
                 except: pass

        if hasattr(self, 'timeline'):
            self.timeline.load_background_image()
            self.timeline.update()

        self.load_sounds()

        base_sounds = get_base_path()
        if not base_sounds.endswith("sounds"):
            base_sounds = os.path.join(base_sounds, "sounds")

        icon_name = "icon_pre.png" if PREVIEW_VERSION else "icon.png"
        i_src = os.path.join(base_sounds, icon_name)
        i_dst = self.resource_directory / icon_name

        if not i_dst.exists() and os.path.exists(i_src):
            try:
                shutil.copy2(i_src, i_dst)
            except:
                pass

        if i_dst.exists():
            app_icon = QIcon(str(i_dst))
            self.setWindowIcon(app_icon)
            QApplication.setWindowIcon(app_icon)

    def setup_custom_maps_path(self):
        if sys.platform.startswith("linux"):
            self.game_custom_maps_path = get_editor_data_directory().parent / "unity3d" / "D-CELL GAMES" / "UNBEATABLE" / "CustomSongs"
        else:
            self.game_custom_maps_path = get_editor_data_directory().parent / "D-CELL GAMES" / "UNBEATABLE" / "CustomSongs"

        try:
            self.game_custom_maps_path.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

    def load_sounds(self):
        self.reset_metronome_schedule()
        for sound in list(self.sounds.values()):
            sound.free()
        self.sounds.clear()
        if self.metronome_sound:
            self.metronome_sound.free()
            self.metronome_sound = None
            
        base_sounds = get_base_path()
        if not base_sounds.endswith("sounds"):
            base_sounds = os.path.join(base_sounds, "sounds")

        bg_src_dir = os.path.join(base_sounds, "backgrounds")
        bg_dst_dir = self.resource_directory / "backgrounds"
        
        if os.path.exists(bg_src_dir) and not bg_dst_dir.exists():
            try:
                shutil.copytree(bg_src_dir, bg_dst_dir)
            except:
                pass

        for key in list(SOUND_FILES_MAP):
            if key.startswith("UI Drag P") or key.startswith("UI Scroll P") or key.startswith("UI Toast Enter V") or key.startswith("UI Toast Exit V") or key.startswith("UI Cover Enter V"):
                SOUND_FILES_MAP.pop(key, None)
        self.toast_enter_sound_variants = []
        self.toast_exit_sound_variants = []
        self.project_cover_enter_sound_variants = []

        pitch_sources = []

        for key, filename in list(SOUND_FILES_MAP.items()):
            target_path = self.resource_directory / filename
            
            if not target_path.exists():
                source_path = os.path.join(base_sounds, filename)
                if os.path.exists(source_path):
                    try:
                        shutil.copy2(source_path, target_path)
                    except:
                        pass

            if key in ('UI Drag', 'UI Scroll') and target_path.exists():
                pitch_sources.append((key, filename))
            
            if target_path.exists():
                try:
                    if key == 'Metronome':
                        self.metronome_sound = self.audio_engine.load_sound(target_path)
                    else:
                        self.sounds[filename] = self.audio_engine.load_sound(target_path)
                        if key.startswith("UI"):
                             self.sounds[filename].set_volume(self.get_effective_ui_volume())
                        else:
                             self.sounds[filename].set_volume(self.get_effective_fx_volume())
                except Exception as e:
                    pass

        custom_hitsound_files = set()
        for note in getattr(self, "custom_notes", []):
            for type_data in note.get("types", []):
                hitsound = str(type_data.get("hitsound") or "")
                if not hitsound.startswith("custom:"):
                    continue
                filename = hitsound.removeprefix("custom:")
                if filename and Path(filename).name == filename:
                    custom_hitsound_files.add(filename)
        for filename in custom_hitsound_files:
            target_path = self.resource_directory / filename
            if not target_path.is_file():
                continue
            try:
                self.sounds[filename] = self.audio_engine.load_sound(target_path)
                self.sounds[filename].set_volume(self.get_effective_fx_volume())
            except Exception:
                pass

        try:
            import hashlib
            note_filename = ORIGINAL_SOUND_FILES_MAP.get('Note')
            hold_filename = ORIGINAL_SOUND_FILES_MAP.get('Hold Start')
            if note_filename and hold_filename:
                note_target = self.resource_directory / note_filename
                hold_target = self.resource_directory / hold_filename
                
                base_sounds_dir = get_base_path()
                if not base_sounds_dir.endswith("sounds"):
                    base_sounds_dir = os.path.join(base_sounds_dir, "sounds")
                    
                note_orig = os.path.join(base_sounds_dir, note_filename)
                hold_orig = os.path.join(base_sounds_dir, hold_filename)
                
                def get_hash(path):
                    try:
                        with open(path, 'rb') as f:
                            return hashlib.file_digest(f, 'md5').hexdigest()
                    except:
                        return ""
                
                note_orig_hash = get_hash(note_orig)
                hold_orig_hash = get_hash(hold_orig)
                self.is_note_default = (get_hash(note_target) == note_orig_hash) if note_orig_hash else False
                self.is_hold_default = (get_hash(hold_target) == hold_orig_hash) if hold_orig_hash else False
                self.is_default_conflict_active = self.is_note_default and self.is_hold_default
            else:
                self.is_default_conflict_active = False
        except Exception as e:
            self.is_default_conflict_active = False

        if pitch_sources:
            for key, filename in pitch_sources:
                source_sound = self.sounds.get(filename)
                if not source_sound:
                    continue
                for i in range(-24, 25):
                    if i == 0:
                        continue
                    name = f"{key} P{i}"
                    sound = source_sound.create_variant(2 ** ((i * 0.5) / 12.0))
                    sound.set_volume(self.get_effective_ui_volume())
                    self.sounds[name] = sound
                    SOUND_FILES_MAP[name] = name

        toast_enter_filename = SOUND_FILES_MAP.get("UI Toast Enter")
        toast_enter_sound = self.sounds.get(toast_enter_filename)
        if toast_enter_sound:
            for index, semitones in enumerate((-0.75, -0.45, -0.2, 0.2, 0.45, 0.75), 1):
                name = f"UI Toast Enter V{index}"
                sound = toast_enter_sound.create_variant(2 ** (semitones / 12.0))
                sound.set_volume(self.get_effective_ui_volume())
                self.sounds[name] = sound
                SOUND_FILES_MAP[name] = name
                self.toast_enter_sound_variants.append(name)

        toast_exit_filename = SOUND_FILES_MAP.get("UI Toast Exit")
        toast_exit_sound = self.sounds.get(toast_exit_filename)
        if toast_exit_sound:
            for index, semitones in enumerate((-0.75, -0.45, -0.2, 0.2, 0.45, 0.75), 1):
                name = f"UI Toast Exit V{index}"
                sound = toast_exit_sound.create_variant(2 ** (semitones / 12.0))
                sound.set_volume(self.get_effective_ui_volume())
                self.sounds[name] = sound
                SOUND_FILES_MAP[name] = name
                self.toast_exit_sound_variants.append(name)

        cover_enter_filename = SOUND_FILES_MAP.get("UI Cover Enter")
        cover_enter_sound = self.sounds.get(cover_enter_filename)
        if cover_enter_sound:
            for index, semitones in enumerate((-0.9, -0.65, -0.4, -0.15, 0.15, 0.4, 0.65, 0.9), 1):
                name = f"UI Cover Enter V{index}"
                sound = cover_enter_sound.create_variant(2 ** (semitones / 12.0))
                sound.set_volume(self.get_effective_ui_volume())
                self.sounds[name] = sound
                SOUND_FILES_MAP[name] = name
                self.project_cover_enter_sound_variants.append(name)

    def on_update_channel_selected(self, channel):
        if channel not in ("Stable", "Preview"):
            return
        previous_channel = getattr(self, "update_channel", "Stable")
        if channel != previous_channel:
            self.discard_pending_update()
        self.update_channel = channel
        self.save_game_config()
        self.check_updates(channel, force=True)

    def set_background_download_button_enabled(self, enabled):
        dialog = getattr(self, "settings_dialog", None)
        button = getattr(dialog, "get_backgrounds_btn", None) if dialog is not None else None
        if button is not None:
            button.setEnabled(bool(enabled))

    def start_background_download(self):
        worker = getattr(self, "background_download_worker", None)
        if worker is not None and worker.isRunning():
            return
        destination = self.resource_directory / "backgrounds"
        entry = self.save_toast.show_message(
            "Downloading backgrounds... 0%",
            duration=None,
            background_color="#50AB4F",
            persistent=True,
            closable=False,
            key="background_download",
            flingable=False,
            reserve_text="Downloading backgrounds... 100%",
        )
        entry.set_progress(0)
        branch = "dev" if PREVIEW_VERSION else "main"
        worker = BackgroundDownloadWorker(destination, branch, self)
        self.background_download_worker = worker
        self.set_background_download_button_enabled(False)
        worker.progress.connect(lambda value, current_worker=worker: self.update_background_download_progress(value, current_worker))
        worker.downloaded.connect(lambda filenames, current_worker=worker: self.finish_background_download(filenames, current_worker))
        worker.failed.connect(lambda message, current_worker=worker: self.fail_background_download(message, current_worker))
        worker.finished.connect(lambda current_worker=worker: self.finish_background_download_worker(current_worker))
        worker.start()

    def update_background_download_progress(self, value, worker):
        if getattr(self, "background_download_worker", None) is not worker:
            return
        entry = self.save_toast.find_entry("background_download")
        if entry is None:
            return
        value = max(0, min(100, int(value)))
        entry.set_progress(value)
        entry.set_message(f"Downloading backgrounds... {value}%")

    def finish_background_download(self, filenames, worker):
        if getattr(self, "background_download_worker", None) is not worker:
            return
        entry = self.save_toast.find_entry("background_download")
        if entry is not None:
            entry.set_progress(100)
            entry.set_action(None)
            entry.set_close_available(False)
            entry.exiting = True
            activate_ui_animation(self.save_toast)
        dialog = getattr(self, "settings_dialog", None)
        if dialog is not None and hasattr(dialog, "refresh_background_choices"):
            dialog.refresh_background_choices()

    def fail_background_download(self, message, worker):
        if getattr(self, "background_download_worker", None) is not worker:
            return
        entry = self.save_toast.show_message(
            "Background download failed",
            duration=None,
            background_color="#B5505A",
            persistent=True,
            closable=True,
            key="background_download",
            flingable=False,
        )
        entry.setToolTip(str(message))
        entry.set_progress(None)

    def finish_background_download_worker(self, worker):
        if getattr(self, "background_download_worker", None) is worker:
            self.background_download_worker = None
            self.set_background_download_button_enabled(True)

    def discard_pending_update(self, close_toast=True):
        pending = getattr(self, "_pending_update", None)
        worker = getattr(self, "update_download_worker", None)
        if worker is not None and worker.isRunning():
            worker._discarded_update = True
            worker.requestInterruption()
        self._pending_update = None
        self._queued_update_install = None
        if pending:
            try:
                download_path = Path(pending["download"])
                if download_path.is_file() or download_path.is_symlink():
                    download_path.unlink()
            except OSError:
                pass
        if close_toast:
            entry = self.save_toast.find_entry("available_update")
            if entry is not None:
                entry.set_action(None)
                entry.set_close_available(False)
                entry.exiting = True
                activate_ui_animation(self.save_toast)

    def manual_update_check_remaining(self):
        return max(0.0, self._manual_update_check_available_at - time.monotonic())

    def request_manual_update_check(self):
        if self.manual_update_check_remaining() > 0.0:
            return False
        requested_channel = getattr(self, "update_channel", "Stable")
        if any(thread.isRunning() and thread.channel == requested_channel for thread in getattr(self, "_update_check_threads", ())):
            self.save_toast.show_message("Update check already in progress", background_color="#555555")
            return False
        self._manual_update_check_available_at = time.monotonic() + 180.0
        self.check_updates(requested_channel, manual=True, force=True)
        return True

    def update_last_checked_time(self):
        self._update_last_checked_at = time.time()
        dialog = getattr(self, "settings_dialog", None)
        if dialog is not None and hasattr(dialog, "search_update_last_checked_label"):
            dialog.update_search_update_button()

    def check_updates(self, channel=None, manual=False, force=False):
        if MICROSOFT_STORE_BUILD:
            return
        requested_channel = channel if channel in ("Stable", "Preview") else getattr(self, "update_channel", "Stable")
        if self._update_checks_disabled_for_session and not manual and not force:
            return
        if not manual and not force and self.save_toast.find_entry("available_update") is not None:
            return
        if any(thread.isRunning() and thread.channel == requested_channel for thread in getattr(self, "_update_check_threads", ())):
            if manual:
                self.save_toast.show_message("Update check already in progress", background_color="#555555")
            return
        self._last_requested_update_channel = requested_channel
        if not hasattr(self, "_update_check_threads"):
            self._update_check_threads = set()
        thread = UpdateChecker(requested_channel, self)
        self._update_check_threads.add(thread)
        thread.checked.connect(lambda version, result_channel, is_manual=manual, is_forced=force: self.on_update_check_result(version, result_channel, is_manual, is_forced))
        thread.failed.connect(lambda message, result_channel, is_manual=manual: self.on_update_check_failed(message, result_channel, is_manual))
        thread.finished.connect(lambda worker=thread: self._update_check_threads.discard(worker))
        thread.start()

    def on_update_check_result(self, version, channel, manual=False, force=False):
        if channel != getattr(self, "_last_requested_update_channel", channel):
            return
        self.update_last_checked_time()
        if not version:
            if manual:
                self.save_toast.show_message(
                    f"{channel} is up to date",
                    background_color="#555555",
                )
            return
        if self._update_checks_disabled_for_session and not manual and not force:
            return
        self.ensure_release_changelog_cached(version)
        if manual:
            self.show_update_popup(version, channel)
        else:
            QTimer.singleShot(2000, lambda: self.show_delayed_update_popup(version, channel, force))

    def on_update_check_failed(self, message, channel, manual=False):
        if channel == getattr(self, "_last_requested_update_channel", channel):
            self.update_last_checked_time()
        if manual and channel == getattr(self, "_last_requested_update_channel", channel):
            entry = self.save_toast.show_message("Could not check for updates", background_color="#555555")
            entry.setToolTip(message)

    def show_delayed_update_popup(self, version, channel, force=False):
        if (force or not self._update_checks_disabled_for_session) and channel == getattr(self, "_last_requested_update_channel", channel):
            self.show_update_popup(version, channel)

    def play_update_exit_sound(self):
        self.play_ui_sound("UI Update Exit")

    def dismiss_update_popup(self):
        self._update_checks_disabled_for_session = True
        self.update_check_timer.stop()
        self.play_update_exit_sound()

    def show_update_popup(self, version, channel="Stable"):
        display_version = str(version)
        if not display_version.lower().startswith("v"):
            display_version = f"v{display_version}"
        changelog_action = lambda: self.show_update_changelog(str(version))
        pending = getattr(self, "_pending_update", None)
        if pending and pending.get("ready") and pending.get("version") == str(version) and pending.get("channel") == str(channel):
            entry = self.save_toast.show_message(
                "Update ready - click to install now",
                duration=None,
                background_color="#50AB4F",
                on_click=self.install_ready_update_now,
                persistent=True,
                closable=True,
                key="available_update",
                flingable=False,
                on_close=self.dismiss_update_popup,
                reserve_text="Update ready - click to install now",
                secondary_text="Changelog",
                on_secondary_click=changelog_action,
            )
            entry.set_progress(None)
            return
        if pending and pending.get("ready"):
            self.discard_pending_update(close_toast=False)
            pending = None
        worker = getattr(self, "update_download_worker", None)
        if worker is not None and worker.isRunning() and not getattr(worker, "_discarded_update", False):
            return
        blocked = not self.can_install_updates()
        prefix = "[BLOCKED] " if blocked else ""
        action = "Installation unavailable" if blocked else "Click to install"
        self.save_toast.show_message(
            f"{prefix}{channel} {display_version} - {action}",
            duration=None,
            background_color="#50AB4F",
            on_click=None if blocked else lambda: self.start_update_install(str(version), channel),
            persistent=True,
            closable=True,
            key="available_update",
            flingable=False,
            on_close=self.dismiss_update_popup,
            reserve_text="Update ready - click to install now",
            secondary_text="Changelog",
            on_secondary_click=changelog_action,
        )

    def show_update_changelog(self, version):
        version = str(version)
        existing = getattr(self, "_changelog_dialog", None)
        if existing is not None and not sip.isdeleted(existing):
            if existing.release_tag == version:
                existing.parentWidget().raise_()
                return
            existing.reject()
        host = EmbeddedPopupHost(self.centralWidget(), return_focus=QApplication.focusWidget())
        dialog = ReleaseChangelogDialog(version, host)
        dialog.release_tag = version
        self._changelog_dialog = dialog
        host.closed.connect(lambda current=dialog: setattr(self, "_changelog_dialog", None) if getattr(self, "_changelog_dialog", None) is current else None)
        host.present(dialog)
        cached_body = self.ensure_release_changelog_cached(version)
        if cached_body is not None:
            dialog.show_content(cached_body)

    def ensure_release_changelog_cached(self, version):
        version = str(version)
        if not hasattr(self, "_release_changelog_cache"):
            self._release_changelog_cache = {}
        cached_body = self._release_changelog_cache.get(version)
        if isinstance(cached_body, str):
            return cached_body
        if version in getattr(self, "_changelog_fetches", {}):
            return None
        worker = ReleaseChangelogWorker(version, self)
        if not hasattr(self, "_changelog_workers"):
            self._changelog_workers = set()
        if not hasattr(self, "_changelog_fetches"):
            self._changelog_fetches = {}
        self._changelog_workers.add(worker)
        self._changelog_fetches[version] = worker
        worker.loaded.connect(lambda markdown, tag=version: self.on_release_changelog_loaded(tag, markdown))
        worker.failed.connect(lambda message, tag=version: self.on_release_changelog_failed(tag, message))
        worker.finished.connect(lambda: self._changelog_workers.discard(worker))
        worker.finished.connect(lambda tag=version: self._changelog_fetches.pop(tag, None))
        worker.finished.connect(worker.deleteLater)
        worker.start()
        return None

    def on_release_changelog_loaded(self, version, markdown):
        self._release_changelog_cache.pop(version, None)
        self._release_changelog_cache[version] = markdown
        while len(self._release_changelog_cache) > 8:
            self._release_changelog_cache.pop(next(iter(self._release_changelog_cache)))
        dialog = getattr(self, "_changelog_dialog", None)
        if dialog is not None and not sip.isdeleted(dialog) and dialog.release_tag == version:
            dialog.show_content(markdown)

    def on_release_changelog_failed(self, version, message):
        dialog = getattr(self, "_changelog_dialog", None)
        if dialog is not None and not sip.isdeleted(dialog) and dialog.release_tag == version:
            dialog.show_content(f"Could not load the changelog.\n\n{message}")

    def can_install_updates(self):
        if MICROSOFT_STORE_BUILD:
            return False
        if not is_packaged_application():
            return False
        if os.path.exists("/.flatpak-info") or os.environ.get("FLATPAK_ID"):
            return False
        return sys.platform.startswith("win") or sys.platform.startswith("linux")

    @staticmethod
    def update_executable_name(version):
        clean_version = str(version).strip()
        if not clean_version.lower().startswith("v"):
            clean_version = f"v{clean_version}"
        suffix = ".exe" if sys.platform.startswith("win") else ".AppImage" if sys.platform.startswith("linux") else ""
        return f"CBM_Editor_{clean_version}{suffix}"

    @staticmethod
    def update_asset_name(version):
        executable_name = MainWindow.update_executable_name(version)
        if sys.platform.startswith("win"):
            return f"{Path(executable_name).stem}.zip"
        if sys.platform.startswith("linux"):
            return f"{executable_name}.tar.gz"
        return executable_name

    def show_update_error(self, message, version=None, channel=None):
        pending = getattr(self, "_pending_update", None)
        version = str(version if version is not None else pending.get("version", "") if pending else "")
        channel = str(channel if channel is not None else pending.get("channel", "Update") if pending else "Update")
        display_version = version if version.lower().startswith("v") else f"v{version}" if version else ""
        label = f"{channel} {display_version} update failed".replace("  ", " ").strip()
        entry = self.save_toast.find_entry("available_update")
        if entry is None:
            entry = self.save_toast.show_message(
                label,
                duration=None,
                background_color="#B5505A",
                persistent=True,
                closable=True,
                key="available_update",
                flingable=False,
                on_close=self.dismiss_update_popup,
                reserve_text="Click to update now or discard to update on close",
            )
        else:
            entry.set_message(label)
            entry.set_background_color("#B5505A")
        entry.setToolTip(str(message))
        entry.set_progress(None)
        entry.set_close_available(True)
        if version and channel in ("Stable", "Preview"):
            entry.set_action(lambda: self.start_update_install(version, channel))

    def show_update_blocked(self, message, version=None, channel=None):
        pending = getattr(self, "_pending_update", None)
        version = str(version if version is not None else pending.get("version", "") if pending else "")
        channel = str(channel if channel is not None else pending.get("channel", "Update") if pending else "Update")
        display_version = version if version.lower().startswith("v") else f"v{version}" if version else ""
        self.discard_pending_update(close_toast=False)
        label = f"{channel} {display_version} installation was blocked".replace("  ", " ").strip()
        entry = self.save_toast.find_entry("available_update")
        if entry is None:
            entry = self.save_toast.show_message(
                label,
                duration=None,
                background_color="#B5505A",
                persistent=True,
                closable=True,
                key="available_update",
                flingable=False,
                on_close=self.dismiss_update_popup,
                reserve_text="Click to update now or discard to update on close",
            )
        else:
            entry.set_message(label)
            entry.set_background_color("#B5505A")
        entry.setToolTip(str(message))
        entry.set_progress(None)
        entry.set_action(None)
        entry.set_close_available(True)

    def pending_update_file_is_valid(self, pending):
        try:
            download = Path(pending["download"])
            target = Path(pending["target"])
            expected_size = int(pending.get("download_size") or 0)
            expected_hash = str(pending.get("download_sha256") or "").casefold()
            junction_check = getattr(download, "is_junction", None)
            if download.is_symlink() or (junction_check and junction_check()) or not download.is_file():
                return False
            if download.parent.resolve(strict=True) != target.parent.resolve(strict=True):
                return False
            if expected_size <= 0 or download.stat().st_size != expected_size or not expected_hash:
                return False
            with download.open("rb") as handle:
                if sys.platform.startswith("win") and handle.read(2) != b"MZ":
                    return False
                if sys.platform.startswith("linux"):
                    handle.seek(0)
                    if handle.read(4) != b"\x7fELF":
                        return False
                handle.seek(0)
                digest = hashlib.sha256()
                while True:
                    chunk = handle.read(4 * 1024 * 1024)
                    if not chunk:
                        break
                    digest.update(chunk)
            return digest.hexdigest().casefold() == expected_hash
        except (OSError, ValueError, TypeError):
            return False

    def start_update_install(self, version, channel):
        if not self.can_install_updates():
            return
        existing_worker = getattr(self, "update_download_worker", None)
        if existing_worker is not None and existing_worker.isRunning():
            if getattr(existing_worker, "_discarded_update", False):
                self._queued_update_install = (str(version), str(channel))
            return

        previous = getattr(self, "_pending_update", None)
        if previous and previous.get("ready"):
            try:
                previous_download = Path(previous["download"])
                if previous_download.is_file():
                    previous_download.unlink()
            except Exception as error:
                self.show_update_error(error, version, channel)
                return
            self._pending_update = None

        asset_name = self.update_asset_name(version)
        if Path(asset_name).name != asset_name:
            self.show_update_error("The update asset name is invalid.", version, channel)
            return
        current_executable = get_application_executable_path()
        if current_executable is None:
            self.show_update_error("The running application file could not be located.", version, channel)
            return
        installed_update = is_installation_active()
        if installed_update:
            target_executable = get_installed_executable(False)
        else:
            target_executable = current_executable.parent / self.update_executable_name(version)
        if target_executable.exists() and target_executable != current_executable:
            self.show_update_error(f"The target application already exists:\n{target_executable.name}", version, channel)
            return
        download_path = target_executable.parent / f".{self.update_executable_name(version)}.download"
        self._pending_update = {
            "version": str(version),
            "channel": str(channel),
            "asset_name": asset_name,
            "current": current_executable,
            "target": target_executable,
            "download": download_path,
            "installed": installed_update,
            "ready": False,
            "restart_after_update": False,
            "download_size": 0,
            "download_sha256": "",
        }

        display_version = str(version)
        if not display_version.lower().startswith("v"):
            display_version = f"v{display_version}"
        entry = self.save_toast.find_entry("available_update")
        if entry is None:
            entry = self.save_toast.show_message(
                "",
                duration=None,
                background_color="#50AB4F",
                persistent=True,
                closable=True,
                key="available_update",
                flingable=False,
                on_close=self.dismiss_update_popup,
                reserve_text="Update ready - click to install now",
                secondary_text="Changelog",
                on_secondary_click=lambda: self.show_update_changelog(str(version)),
            )
        entry.set_action(None)
        entry.set_close_available(False)
        entry.set_progress(0)
        entry.set_message(f"Installing {channel} {display_version}... 0%")

        worker = UpdateDownloadWorker(version, asset_name, download_path, self)
        worker._discarded_update = False
        self.update_download_worker = worker
        def update_download_progress(value):
            if getattr(worker, "_discarded_update", False):
                return
            value = max(0, min(100, int(value)))
            entry.set_progress(value)
            entry.set_message(f"Installing {channel} {display_version}... {value}%")
        worker.progress.connect(update_download_progress)
        worker.downloaded.connect(lambda path, current_worker=worker: self.finish_update_download(path, current_worker))
        worker.failed.connect(lambda message, current_worker=worker: self.fail_update_download(message, current_worker))
        worker.blocked.connect(lambda message, current_worker=worker: self.block_update_download(message, current_worker))
        worker.finished.connect(lambda current_worker=worker: self.finish_update_download_worker(current_worker))
        worker.start()

    def fail_update_download(self, message, worker=None):
        if worker is not None and getattr(worker, "_discarded_update", False):
            return
        pending = getattr(self, "_pending_update", None)
        version = pending.get("version") if pending else None
        channel = pending.get("channel") if pending else None
        self.discard_pending_update(close_toast=False)
        self.show_update_error(message, version, channel)

    def block_update_download(self, message, worker=None):
        if worker is not None and getattr(worker, "_discarded_update", False):
            return
        self.show_update_blocked(message)

    def finish_update_download(self, downloaded_path, worker=None):
        if worker is not None and getattr(worker, "_discarded_update", False):
            try:
                Path(downloaded_path).unlink(missing_ok=True)
            except OSError:
                pass
            return
        pending = getattr(self, "_pending_update", None)
        if not pending or Path(downloaded_path) != pending["download"]:
            return
        pending["download_size"] = int(getattr(worker, "download_size", 0))
        pending["download_sha256"] = str(getattr(worker, "download_sha256", ""))
        if not self.pending_update_file_is_valid(pending):
            self.show_update_blocked("The downloaded update file was removed or changed.")
            return
        pending["ready"] = True
        entry = self.save_toast.find_entry("available_update")
        if entry is not None:
            display_version = str(pending["version"])
            if not display_version.lower().startswith("v"):
                display_version = f"v{display_version}"
            entry.set_progress(None)
            entry.set_message("Update ready - click to install now")
            entry.set_action(self.install_ready_update_now)
            entry.set_close_available(True)

    def finish_update_download_worker(self, worker):
        if getattr(self, "update_download_worker", None) is worker:
            self.update_download_worker = None
        queued = getattr(self, "_queued_update_install", None)
        if not queued:
            return
        self._queued_update_install = None
        version, channel = queued
        if channel == getattr(self, "update_channel", "Stable"):
            QTimer.singleShot(0, lambda: self.start_update_install(version, channel))

    def install_ready_update_now(self):
        pending = getattr(self, "_pending_update", None)
        if not pending or not pending.get("ready") or pending.get("helper_launched"):
            return
        if not self.confirm_unsaved_changes("update"):
            return
        pending["restart_after_update"] = True
        self._update_shutdown_approved = True
        self.close()

    def launch_update_helper(self, pending):
        if not self.pending_update_file_is_valid(pending):
            raise UpdateFileUnavailableError("The downloaded update file was removed or changed.")
        current = Path(pending["current"]).resolve(strict=True)
        downloaded = Path(pending["download"]).resolve(strict=True)
        target = Path(pending["target"]).resolve()
        same_path = lambda first, second: os.path.normcase(os.path.abspath(str(first))) == os.path.normcase(os.path.abspath(str(second)))
        if not same_path(target.parent, current.parent):
            raise RuntimeError("The update target is outside the application folder.")
        if not same_path(downloaded.parent, target.parent):
            raise RuntimeError("The update download is outside the application folder.")
        backup = target.with_name(WINDOWS_UPDATE_BACKUP_FILENAME) if sys.platform.startswith("win") and same_path(current, target) else None
        marker = target.parent / WINDOWS_UPDATE_CLEANUP_FILENAME if sys.platform.startswith("win") else None
        if backup is not None and (backup.exists() or backup.is_symlink()):
            raise RuntimeError("A previous update backup still exists.")
        if marker is not None and (marker.exists() or marker.is_symlink()):
            raise RuntimeError("A previous update cleanup is still pending.")

        helper_env = get_install_helper_environment()
        helper_env.update({
            "CBM_UPDATE_OLD": str(current),
            "CBM_UPDATE_DOWNLOADED": str(downloaded),
            "CBM_UPDATE_TARGET": str(target),
            "CBM_UPDATE_PID": str(os.getpid()),
            "CBM_UPDATE_RESTART": "1" if pending.get("restart_after_update") else "0",
            "CBM_UPDATE_SIZE": str(int(pending["download_size"])),
            "CBM_UPDATE_SHA256": str(pending["download_sha256"]),
        })

        if sys.platform.startswith("win"):
            helper_env.update({
                "CBM_UPDATE_BACKUP": str(backup) if backup is not None else "",
                "CBM_UPDATE_MARKER": str(marker),
                "CBM_UPDATE_MARKER_TEMP": str(marker.with_name(f"{marker.name}.tmp")),
                "CBM_UPDATE_BLOCKED_MARKER": str(target.parent / WINDOWS_UPDATE_BLOCKED_FILENAME),
            })
            helper_script = (
                "$ErrorActionPreference='Stop'; "
                "$old=$env:CBM_UPDATE_OLD; $downloaded=$env:CBM_UPDATE_DOWNLOADED; "
                "$target=$env:CBM_UPDATE_TARGET; $backup=$env:CBM_UPDATE_BACKUP; "
                "$marker=$env:CBM_UPDATE_MARKER; $markerTemp=$env:CBM_UPDATE_MARKER_TEMP; "
                "$blockedMarker=$env:CBM_UPDATE_BLOCKED_MARKER; "
                "$expectedSize=[int64]$env:CBM_UPDATE_SIZE; $expectedHash=$env:CBM_UPDATE_SHA256; "
                "$processId=[int]$env:CBM_UPDATE_PID; "
                "function Test-CbmFile([string]$path) { try { "
                "if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return $false }; "
                "$item=Get-Item -LiteralPath $path -ErrorAction Stop; "
                "if ([int64]$item.Length -ne $expectedSize) { return $false }; "
                "$hash=(Get-FileHash -LiteralPath $path -Algorithm SHA256 -ErrorAction Stop).Hash; "
                "return [string]::Equals($hash,$expectedHash,[StringComparison]::OrdinalIgnoreCase) "
                "} catch { return $false } }; "
                "function Test-CbmPresence([string]$path) { try { return (Test-Path -LiteralPath $path -PathType Leaf) -and ([int64](Get-Item -LiteralPath $path -ErrorAction Stop).Length -eq $expectedSize) } catch { return $false } }; "
                "Wait-Process -Id $processId -ErrorAction SilentlyContinue; "
                "$same=[string]::Equals([IO.Path]::GetFullPath($old),[IO.Path]::GetFullPath($target),[StringComparison]::OrdinalIgnoreCase); "
                "$backupCreated=$false; $targetCreated=$false; "
                "try { "
                "if (-not (Test-CbmFile $downloaded)) { throw 'The staged update is missing or invalid.' }; "
                "if ($same) { "
                "if ([string]::IsNullOrWhiteSpace($backup) -or (Test-Path -LiteralPath $backup)) { throw 'The update backup path is unavailable.' }; "
                "Move-Item -LiteralPath $old -Destination $backup -ErrorAction Stop; $backupCreated=$true "
                "} elseif (Test-Path -LiteralPath $target) { throw 'The update target already exists.' }; "
                "Move-Item -LiteralPath $downloaded -Destination $target -ErrorAction Stop; $targetCreated=$true; "
                "if (-not (Test-CbmFile $target)) { throw 'The installed update was blocked or changed.' }; "
                "Start-Sleep -Milliseconds 1200; "
                "if (-not (Test-CbmFile $target)) { throw 'The installed update was removed.' }; "
                "$backupValue=$(if($backupCreated){$backup}else{''}); "
                "$state=[ordered]@{old=$old;target=$target;backup=$backupValue;size=$expectedSize;sha256=$expectedHash}; "
                "$json=$state | ConvertTo-Json -Compress; "
                "[IO.File]::WriteAllText($markerTemp,$json,(New-Object Text.UTF8Encoding($false))); "
                "Move-Item -LiteralPath $markerTemp -Destination $marker -ErrorAction Stop; "
                "if (Test-Path -LiteralPath $blockedMarker -PathType Leaf) { Remove-Item -LiteralPath $blockedMarker -Force -ErrorAction SilentlyContinue }; "
                "if ($env:CBM_UPDATE_RESTART -eq '1') { "
                "Start-Process -FilePath $target -WorkingDirectory (Split-Path -LiteralPath $target) -ErrorAction Stop; "
                "Start-Sleep -Milliseconds 1500; "
                "if (-not (Test-CbmPresence $target)) { throw 'Security software removed the updated application.' } "
                "} else { "
                "$deadline=[DateTime]::UtcNow.AddSeconds(10); "
                "while ([DateTime]::UtcNow -lt $deadline) { Start-Sleep -Milliseconds 250; if (-not (Test-CbmPresence $target)) { throw 'Security software removed the updated application.' } } "
                "} "
                "} catch { "
                "if ($targetCreated -and (Test-Path -LiteralPath $target -PathType Leaf)) { Remove-Item -LiteralPath $target -Force -ErrorAction SilentlyContinue }; "
                "if ($backupCreated -and (Test-Path -LiteralPath $backup -PathType Leaf) -and -not (Test-Path -LiteralPath $old)) { Move-Item -LiteralPath $backup -Destination $old -ErrorAction SilentlyContinue }; "
                "if (Test-Path -LiteralPath $marker -PathType Leaf) { Remove-Item -LiteralPath $marker -Force -ErrorAction SilentlyContinue }; "
                "if (Test-Path -LiteralPath $markerTemp -PathType Leaf) { Remove-Item -LiteralPath $markerTemp -Force -ErrorAction SilentlyContinue }; "
                "try { [IO.File]::WriteAllText($blockedMarker,'blocked',(New-Object Text.UTF8Encoding($false))) } catch {}; "
                "if ($env:CBM_UPDATE_RESTART -eq '1' -and (Test-Path -LiteralPath $old -PathType Leaf)) { Start-Process -FilePath $old -ArgumentList '--update-blocked' -WorkingDirectory (Split-Path -LiteralPath $old) -ErrorAction SilentlyContinue }; "
                "exit 1 "
                "}"
            )
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-WindowStyle",
                    "Hidden",
                    "-Command",
                    helper_script,
                ],
                env=helper_env,
                creationflags=creation_flags,
                close_fds=True,
            )
            return

        helper_script = (
            "old=$CBM_UPDATE_OLD; downloaded=$CBM_UPDATE_DOWNLOADED; "
            "target=$CBM_UPDATE_TARGET; process_id=$CBM_UPDATE_PID; "
            "while kill -0 \"$process_id\" 2>/dev/null; do sleep 0.1; done; "
            "if [ -f \"$downloaded\" ] && { [ \"$old\" = \"$target\" ] || [ ! -e \"$target\" ]; }; then "
            "chmod 755 \"$downloaded\" && mv -- \"$downloaded\" \"$target\" && "
            "{ [ \"$old\" = \"$target\" ] || rm -- \"$old\"; } && "
            "{ [ \"$CBM_UPDATE_RESTART\" != \"1\" ] || { cd -- \"$(dirname -- \"$target\")\" && exec \"$target\" >/dev/null 2>&1; }; }; fi"
        )
        subprocess.Popen(
            ["/bin/sh", "-c", helper_script],
            env=helper_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=True,
        )

    def restart_for_setup(self):
        if not installation_supported():
            return
        if not self.confirm_unsaved_changes("close"):
            return
        if is_packaged_application():
            executable = get_application_executable_path()
            if executable is None:
                StyledWarningDialog(self, "Setup Failed", "The running application file could not be located.").exec()
                return
            command = [str(executable), "--setup"]
        else:
            script = Path(sys.argv[0]).resolve()
            command = [sys.executable, str(script), "--setup"]
        try:
            environment = get_install_helper_environment()
            launch_options = {"cwd": str(Path(command[0]).resolve().parent), "env": environment, "close_fds": True}
            if sys.platform.startswith("linux"):
                launch_options["start_new_session"] = True
            subprocess.Popen(command, **launch_options)
        except Exception as error:
            StyledWarningDialog(self, "Setup Failed", str(error)).exec()
            return
        self._update_shutdown_approved = True
        QApplication.quit()
