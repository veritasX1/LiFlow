"""Ein Hinweis unten im Fenster, der umbricht und jeden Text so zeigt, wie er ist (Karte 7d2a5830)."""
from gi.repository import Adw, Gtk, Pango


def neuer_hinweis(text, timeout=5, knopf=None):
    """Adw.Toast allein zeigt eine Zeile und schneidet den Rest ab; „&“ oder „<“ in einem Namen machen den Text dort ungültig.
    Die Höhe kommt aus dem umbrochenen Text: Das Fenster gibt einem Hinweis sonst nur die Höhe einer Zeile."""
    label = Gtk.Label(label=str(text), wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, natural_wrap_mode=Gtk.NaturalWrapMode.NONE, xalign=0,
                      css_classes=["heading"])

    seen = []

    def platz(shown, _clock):
        """The whole toast asks for its height, not only the text: with a button, text and button stand below each other."""
        toast = shown.get_ancestor(Adw.ToastOverlay) and shown
        while toast is not None and toast.get_css_name() != "toast":
            toast = toast.get_parent()
        if toast is None or toast.get_width() <= 0:
            return True
        now = [toast.get_width(), shown.measure(Gtk.Orientation.VERTICAL, toast.get_width())[1]]          # wider, narrower, larger type
        if now != seen:
            seen[:] = now
            toast.set_size_request(-1, -1)
            css = toast.get_style_context()          # get_width() leaves out margin, border and padding, measure() wants them: too narrow, too high
            sides = sum(box.left + box.right for box in (css.get_margin(), css.get_border(), css.get_padding()))
            toast.set_size_request(-1, toast.measure(Gtk.Orientation.VERTICAL, now[0] + sides)[1])
        return True
    label.add_tick_callback(platz)
    toast = Adw.Toast(custom_title=label, timeout=timeout)
    if knopf:
        toast.set_button_label(knopf)
    toast.text = str(text)
    return toast
