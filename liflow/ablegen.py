"""Projekte ablegen und wiederfinden: Letzte Projekte, vollständige Kopie an einen anderen Ort."""
import errno
import os
import re
import shutil
from pathlib import Path

from .i18n import tr
from . import einstellungen, rettung, umgebung

# So nennt LiFlow Projekte selbst, in allen Sprachen; wer noch so heißt, wird beim ersten Sichern nach einem Namen gefragt.
VON_SELBST = re.compile(r"(Aufnahme|Projekt|Recording|Project|Enregistrement|Projet) [\d.-]{10} \d\d\.\d\d( \(\d+\))?")
HOECHSTENS = 40                 # so viele Projekte außerhalb der Ablage bleiben gemerkt


class Abgebrochen(Exception):
    pass


def ist_projekt(ordner):
    """Auch eine Aufnahme, die durch einen Absturz ohne aufnahme.json blieb; aber keine, die gerade läuft."""
    return ordner.name.endswith(".liflow") and any((ordner / n).is_file() for n in ("aufnahme.json", rettung.ROH, rettung.FILM)) and not rettung.laeuft(ordner)


def projekt_zu(pfad):
    """Das Projekt, das dieser Ordner ist oder in dem er liegt, sonst None."""
    return next((o for o in (Path(pfad), *Path(pfad).parents) if ist_projekt(o)), None)


def bearbeitet(ordner):
    """Zeit der letzten Bearbeitung; Öffnen und Schließen allein zählen nicht."""
    for name in ("projekt.json", "aufnahme.json", rettung.ROH, rettung.FILM):
        try:
            return (ordner / name).stat().st_mtime
        except OSError:
            continue
    return 0.0


def letzte():
    """Alle Projekte der Ablage und die gemerkten von anderswo, zuletzt bearbeitete zuerst. Was gerade nicht da ist (USB-Stick), fehlt nur in der Liste."""
    orte = {*umgebung.ablage().glob("*.liflow"), *map(Path, einstellungen.WERTE["projekte"])}
    da = []
    for o in orte:
        try:
            if ist_projekt(o):
                da.append(o)
        except OSError:
            continue
    return sorted(da, key=bearbeitet, reverse=True)


def merke(ordner):
    """Projekte außerhalb der Ablage merken; die in der Ablage finden sich von selbst."""
    ordner = Path(ordner)
    if ordner.parent != umgebung.ablage():
        alt = [p for p in einstellungen.WERTE["projekte"] if p != str(ordner)]
        einstellungen.setze("projekte", [str(ordner), *alt][:HOECHSTENS])


def dateiname(name):
    return name.strip().replace("/", "-").lstrip(".").removesuffix(".liflow").strip()


def grund(e):
    if e.errno in (errno.ENOSPC, errno.EDQUOT):
        return tr("Dort ist zu wenig Speicherplatz.")
    if e.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
        return tr("In diesen Ordner darf LiFlow nicht schreiben.")
    return e.strerror or str(e)


def kopiere(von, nach, fortschritt=lambda p: None, ab=lambda: False):
    """Vollständige Kopie eines Projekts. Sie entsteht unter einem vorläufigen Namen und heißt erst am Ende richtig; „von“ wird nur gelesen."""
    von, nach = Path(von), Path(nach)
    if nach.exists():
        raise FileExistsError(errno.EEXIST, tr("Dieser Name ist schon vergeben."))
    if von.resolve() in (nach.parent.resolve(), *nach.parent.resolve().parents):
        raise OSError(errno.EINVAL, tr("Ein Projekt kann nicht in sich selbst liegen."))
    dateien, ordner = [], []

    def unlesbar(e):
        raise e
    for wo, unter, namen in os.walk(von, onerror=unlesbar, followlinks=True):
        wo = Path(wo)
        ordner += [(wo / u).relative_to(von) for u in unter]
        dateien += [(d.relative_to(von), d.stat().st_size) for d in map(wo.__truediv__, namen) if not d.name.endswith(".neu")]
    gesamt, fertig = sum(g for _d, g in dateien), 0
    if umgebung.frei(nach.parent) < gesamt + umgebung.MIN_FREI // 5:
        raise OSError(errno.ENOSPC, "")
    teil = nach.with_name(f".{nach.name}.{os.getpid()}.teil")
    teil.mkdir()
    try:
        for o in ordner:
            (teil / o).mkdir(parents=True, exist_ok=True)
        for d, groesse in dateien:
            with open(von / d, "rb") as q, open(teil / d, "wb") as z:
                while block := q.read(4 << 20):
                    if ab():
                        raise Abgebrochen
                    z.write(block)
                    fertig += len(block)
                    fortschritt(fertig / max(1, gesamt))
                z.flush()
                os.fsync(z.fileno())            # auf einem Stick zeigt sich ein Fehler erst beim Schreiben
            if (teil / d).stat().st_size != groesse:
                raise OSError(errno.EIO, tr("Die Kopie ist unvollständig."))
            shutil.copystat(von / d, teil / d)
        if ab():
            raise Abgebrochen
        if nach.exists():
            raise FileExistsError(errno.EEXIST, tr("Dieser Name ist schon vergeben."))
        teil.rename(nach)
    except BaseException:
        shutil.rmtree(teil, ignore_errors=True)
        raise
    return nach
