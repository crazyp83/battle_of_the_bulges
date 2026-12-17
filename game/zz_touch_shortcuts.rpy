# Touch access to the keyboard-only menus (C, A). Touch variant only.
screen quick_menu():
    variant "touch"

    zorder 100

    hbox:
        style_prefix "quick"

        xalign 0.5
        yalign 1.0

        textbutton _("Back") action Rollback()
        textbutton _("Skip") action Skip() alternate Skip(fast=True, confirm=True)
        textbutton _("Auto") action Preference("auto-forward", "toggle")
        textbutton _("Menu") action ShowMenu()
        textbutton _("Gallery") action Function(show_gallery_menu)
        textbutton _("Achievements") action Function(show_achievement_menu)
