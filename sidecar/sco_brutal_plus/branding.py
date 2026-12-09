"""Brand the native Qt desktop surfaces after the upstream widgets are constructed."""
from pathlib import Path

APP_NAME = 'CXL Coop Analyzer'
APP_ID = 'CXLCoopAnalyzer'
VERSION = '2026.12.09.3'
HOMEPAGE = 'https://cxlcoop.com'
UPSTREAM_URL = 'https://github.com/FluffyMaguro/SC2_Coop_Overlay'
PRODUCT_VERSION = f'{APP_NAME} · {VERSION}'


def _remove_widget(owner, name):
    widget = getattr(owner, name)
    widget.hide()
    widget.deleteLater()
    delattr(owner, name)


def _update_links(links, icon):
    # Keep one project homepage and the three public co-op community links.
    links.paypal.clear()
    links.paypal.setOpenExternalLinks(False)
    _remove_widget(links, 'fr_donate')
    del links.img_paypal, links.paypal
    for name in ('discord', 'img_discord', 'github', 'img_github'):
        _remove_widget(links, name)

    links.blog.setText(f'<a href="{HOMEPAGE}">cxlcoop.com</a>')
    links.blog.setToolTip(HOMEPAGE)
    links.img_blog.setPixmap(icon.pixmap(30, 30))
    links.img_battlenet.move(30, 70)
    links.battlenet.move(80, 80)
    links.img_coop_discord.move(300, 74)
    links.coop_discord.move(350, 80)
    links.fr_links.resize(links.fr_links.width(), 140)


def apply(root, ui, window):
    from PyQt5 import QtGui, QtWidgets
    icon = QtGui.QIcon(str(Path(root)/'src/OverlayIcon.ico'))
    app = QtWidgets.QApplication.instance()
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(VERSION)
    app.setWindowIcon(icon)
    window.setWindowTitle(APP_NAME)
    window.setWindowIcon(icon)
    window.tray_icon.setIcon(icon)
    window.tray_icon.setToolTip(PRODUCT_VERSION)
    if hasattr(window, 'show_action'):
        window.show_action.setIcon(icon)
    main = ui.TAB_Main
    title = window.title_bar.new_title
    title.setText(APP_NAME)
    # The upstream theme handler sets its own frameless title on every toggle.
    main.CH_DarkTheme.stateChanged.connect(lambda _state: title.setText(APP_NAME))
    main.LA_Version.setText(VERSION)
    main.LA_Version.setToolTip(PRODUCT_VERSION)
    main.LA_Version.setEnabled(True)
    main.BT_Front_Donate.clicked.disconnect(main.paypal_clicked)
    _remove_widget(main, 'BT_Front_Donate')
    _remove_widget(main, 'IMG_Front_Donate')
    _update_links(ui.TAB_Links, icon)
    notes = getattr(ui, 'WD_patchnotes', None)
    if notes is not None:
        notes.setWindowTitle(APP_NAME + ' · 更新记录')
        notes.la_heading.setText('<h1>上游 SCO 2.48 更新记录</h1>')
