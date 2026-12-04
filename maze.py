#!/usr/bin/env python3
"""Labyrinthe plein écran : la seule façon de quitter l'écran est de sortir du labyrinthe.

  - vraie fenêtre plein écran (SDL3) : le pointeur de la souris est bloqué et caché, la souris
    ne pilote plus que le carré jaune, qui ne traverse pas les murs ;
  - fermer la fenêtre (Alt+F4...), Échap, Ctrl+C... : ignorés ;
  - pendant la partie, les raccourcis de GNOME (Alt+Tab, Super...) et de Ptyxis sont coupés, puis
    remis exactement comme avant à la fin. Sauvegarde : ~/.cache/maze-raccourcis.json ; si le jeu
    est tué brutalement, ils sont remis au lancement suivant, ou avec  python3 maze.py --restaurer
  - issue de secours : Ctrl+Alt+F3 (console texte), puis  pkill -f maze.py

Usage :
  python3 maze.py               # couloirs fins (le plus dur)
  python3 maze.py 2             # couloirs 2x plus larges (plus facile)
  python3 maze.py --sans-troll  # pas de labyrinthe renversé si on sort en moins de 30 s
  python3 maze.py --terminal    # ancienne version dans le terminal (si SDL3 n'est pas là)
  python3 maze.py --restaurer   # remet les raccourcis si jamais ils sont restés coupés
"""
import os
import random
import ctypes
import json
import math
import re
import shutil
import subprocess
import select
import signal
import sys
import termios
import time
import tty

WALL = (40, 200, 90)
FLOOR = (0, 0, 0)
TRAIL = (18, 45, 30)
PLAYER = (255, 215, 0)
EXIT = (255, 255, 255)
START = (70, 70, 70)
MOUSE = re.compile(rb"\x1b\[<(\d+);(\d+);(\d+)[Mm]")


def bg(c):
    return "\x1b[48;2;%d;%d;%dm" % c


STYLES = {   # nom -> (probabilité de prendre la dernière case ajoutée, part des culs-de-sac rouverts)
    "longs couloirs": (1.0, 0.0),             # backtracker : un grand chemin sinueux
    "embranchements": (0.0, 0.0),             # Prim : plein de petites branches et de culs-de-sac
    "mixte": (0.6, 0.0),
    "avec boucles": (1.0, 0.3),               # plusieurs chemins possibles, on peut tourner en rond
}


def generate(gw, gh):
    """Grille gw x gh (impairs) : True = mur. Style tiré au hasard (« growing tree »),
    entrée et sortie au hasard sur deux bords opposés."""
    style = random.choice(list(STYLES))
    newest, braid = STYLES[style]
    g = [[True] * gw for _ in range(gh)]
    x0, y0 = random.randrange(1, gw, 2), random.randrange(1, gh, 2)
    g[y0][x0] = False
    active = [(x0, y0)]
    dirs = ((2, 0), (-2, 0), (0, 2), (0, -2))
    while active:
        i = len(active) - 1 if random.random() < newest else random.randrange(len(active))
        x, y = active[i]
        nb = [(x + dx, y + dy, dx, dy) for dx, dy in dirs
              if 0 < x + dx < gw - 1 and 0 < y + dy < gh - 1 and g[y + dy][x + dx]]
        if not nb:
            active[i] = active[-1]
            active.pop()
            continue
        nx, ny, dx, dy = random.choice(nb)
        g[y + dy // 2][x + dx // 2] = False
        g[ny][nx] = False
        active.append((nx, ny))
    if braid:                                  # rouvre une partie des culs-de-sac -> boucles
        for y in range(1, gh - 1, 2):
            for x in range(1, gw - 1, 2):
                walls = [(x + dx // 2, y + dy // 2) for dx, dy in dirs
                         if 0 < x + dx < gw - 1 and 0 < y + dy < gh - 1 and g[y + dy // 2][x + dx // 2]]
                if len(walls) == 3 and random.random() < braid:
                    wx, wy = random.choice(walls)
                    g[wy][wx] = False

    def door(side):                            # une case du bord, en face d'une case du labyrinthe
        if side == "gauche":
            return 0, random.randrange(1, gh - 1, 2)
        if side == "droite":
            return gw - 1, random.randrange(1, gh - 1, 2)
        if side == "haut":
            return random.randrange(1, gw - 1, 2), 0
        return random.randrange(1, gw - 1, 2), gh - 1

    a = random.choice(["gauche", "droite", "haut", "bas"])
    b = {"gauche": "droite", "droite": "gauche", "haut": "bas", "bas": "haut"}[a]
    start, exit_ = door(a), door(b)
    for x, y in (start, exit_):
        g[y][x] = False
    return g, start, exit_, style


TROLL_DELAY = 30                               # sorti en moins de 30 s ? -> labyrinthe renversé
TROLLS = [
    ("Moins de 30 s ?! Tu triches, c'est sur.", "Allez, on renverse tout. Et la souris aussi :)"),
    ("Trop facile ? Bon, d'accord...", "Labyrinthe a l'envers, souris a l'envers. Amuse-toi bien !"),
    ("Hop hop hop, pas si vite !", "Haut = bas, gauche = droite. Bonne chance :)"),
    ("Bravo champion ! ...ou pas.", "Le vrai labyrinthe commence maintenant. Souris inversee !"),
]


class Troll:
    """Commun aux deux versions : le troll (labyrinthe renversé + souris inversée si on sort trop vite)."""

    def setup_troll(self):
        self.inverse = False                   # souris inversée (après le troll)
        self.troll_ok = "--sans-troll" not in sys.argv

    def label(self):
        return ("SOURIS INVERSEE - " + self.style) if self.inverse else self.style

    def should_troll(self):
        """Sorti trop vite (et pas encore trollé) ?"""
        return self.troll_ok and not self.inverse and time.time() - self.t0 < TROLL_DELAY

    def renverser(self):
        """Tourne le labyrinthe de 180° (entrée et sortie comprises) et inverse la souris."""
        W, H = self.gw - 1, self.gh - 1
        self.g = [row[::-1] for row in self.g[::-1]]
        self.start, self.exit = (W - self.start[0], H - self.start[1]), (W - self.exit[0], H - self.exit[1])
        self.inverse = True


def odd(n):
    return max(n - (1 - n % 2), 5)


class Maze(Troll):
    def __init__(self, scale):
        self.s = max(1, scale)
        self.build()

    def build(self):
        cols, rows = os.get_terminal_size()
        s = self.s
        gw = cols // (2 * s)
        gh = (rows - 1) // s
        gw -= 1 - gw % 2                       # dimensions impaires : murs autour, cellules aux coords impaires
        gh -= 1 - gh % 2
        self.gw, self.gh = max(gw, 5), max(gh, 5)
        self.ox = (cols - self.gw * 2 * s) // 2
        self.oy = 1 + (rows - 1 - self.gh * s) // 2
        self.g, self.start, self.exit, self.style = generate(self.gw, self.gh)
        self.setup_troll()
        self.p = self.start
        self.t0 = time.time()

    def cell(self, x, y, c):
        s = self.s
        out = bg(c)
        for r in range(s):
            out += "\x1b[%d;%dH" % (self.oy + y * s + r + 1, self.ox + x * 2 * s + 1) + " " * (2 * s)
        return out

    def draw_all(self):
        out = ["\x1b[0m\x1b[2J"]
        for y in range(self.gh):
            for x in range(self.gw):
                out.append(self.cell(x, y, WALL if self.g[y][x] else FLOOR))
        out.append(self.cell(*self.start, START))
        out.append(self.cell(*self.exit, EXIT))
        out.append(self.cell(*self.p, PLAYER))
        out.append(self.status())
        return "".join(out)

    def status(self):
        msg = " Pour quitter : sors du labyrinthe (case blanche) avec la souris.   [%s]   %ds " % (self.label(), time.time() - self.t0)
        return "\x1b[1;1H\x1b[0m\x1b[38;2;40;200;90m\x1b[2K" + msg

    def follow(self, tx, ty):
        """Avance vers la souris case par case, en glissant le long des murs."""
        out = []
        x, y = self.p
        for _ in range(4 * (self.gw + self.gh)):
            ddx, ddy = tx - x, ty - y
            if ddx == 0 and ddy == 0:
                break
            sx = (ddx > 0) - (ddx < 0)
            sy = (ddy > 0) - (ddy < 0)
            moves = [(sx, 0), (0, sy)] if abs(ddx) >= abs(ddy) else [(0, sy), (sx, 0)]
            for mx, my in moves:
                if (mx or my) and 0 <= x + mx < self.gw and 0 <= y + my < self.gh and not self.g[y + my][x + mx]:
                    out.append(self.cell(x, y, START if (x, y) == self.start else TRAIL))
                    x, y = x + mx, y + my
                    break
            else:
                break
            if (x, y) == self.exit:
                break
        self.p = (x, y)
        out.append(self.cell(x, y, PLAYER))
        return "".join(out)

    def mouse_to_grid(self, mx, my):
        s = self.s
        gx = (mx - 1 - self.ox) // (2 * s)
        gy = (my - 1 - self.oy) // s
        gx, gy = min(max(gx, 0), self.gw - 1), min(max(gy, 0), self.gh - 1)
        if self.inverse:                       # souris en haut -> on vise en bas, etc.
            gx, gy = self.gw - 1 - gx, self.gh - 1 - gy
        return gx, gy

    def renverser(self):
        super().renverser()
        self.p = self.start


# ---- [raccourcis] ------------------------------------------------------------------------------
BACKUP = os.path.expanduser("~/.cache/maze-raccourcis.json")
LOCK_DIRS = {   # dossier dconf -> schéma (toutes les touches du schéma sont vidées) ou liste de touches
    "/org/gnome/desktop/wm/keybindings/": "org.gnome.desktop.wm.keybindings",
    "/org/gnome/shell/keybindings/": "org.gnome.shell.keybindings",
    "/org/gnome/mutter/keybindings/": "org.gnome.mutter.keybindings",
    "/org/gnome/Ptyxis/Shortcuts/": "org.gnome.Ptyxis.Shortcuts",
    "/org/gnome/settings-daemon/plugins/media-keys/": [
        "logout", "screensaver", "help", "magnifier", "screenreader", "control-center", "home",
        "search", "www", "email", "calculator", "custom-keybindings", "on-screen-keyboard"],
}
LOCK_KEYS = {   # touche dconf seule -> valeur pendant la partie
    "/org/gnome/mutter/overlay-key": "''",                  # touche Super seule
    "/org/gnome/desktop/interface/enable-hot-corners": "false",
}


def run(*cmd, stdin=None):
    try:
        return subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def restore_shortcuts():
    """Remet les raccourcis tels qu'ils étaient (dossiers : reset puis rechargement de la copie)."""
    try:
        with open(BACKUP) as f:
            b = json.load(f)
    except (OSError, ValueError):
        return
    for d, dump in b["dirs"].items():
        run("dconf", "reset", "-f", d)
        if dump.strip():
            run("dconf", "load", d, stdin=dump)
    for k, v in b["keys"].items():
        if v:
            run("dconf", "write", k, v)
        else:
            run("dconf", "reset", k)
    os.remove(BACKUP)


def lock_shortcuts():
    if not shutil.which("dconf"):
        return
    restore_shortcuts()                        # reste d'une partie interrompue : on remet d'abord
    plan = {}
    for d, what in LOCK_DIRS.items():
        if isinstance(what, str):
            lines = run("gsettings", "list-recursively", what).splitlines()
            vals = [l.split(" ", 2)[1:] for l in lines if l.count(" ") >= 2]
            vals = [(k, v) for k, v in vals if v.startswith(("[", "@as", "'"))]
        else:
            vals = [(k, "[") for k in what]
        if vals:
            plan[d] = "[/]\n" + "".join("%s=%s\n" % (k, "''" if v.startswith("'") else "@as []") for k, v in vals)
    backup = {"dirs": {d: run("dconf", "dump", d) for d in plan},
              "keys": {k: run("dconf", "read", k).strip() for k in LOCK_KEYS}}
    os.makedirs(os.path.dirname(BACKUP), exist_ok=True)
    with open(BACKUP + ".tmp", "w") as f:
        json.dump(backup, f)
    os.replace(BACKUP + ".tmp", BACKUP)        # la sauvegarde existe AVANT de toucher à quoi que ce soit
    for d, text in plan.items():
        run("dconf", "load", d, stdin=text)
    for k, v in LOCK_KEYS.items():
        run("dconf", "write", k, v)


def relaunch_fullscreen():
    """Rouvre le jeu dans une nouvelle fenêtre plein écran. Renvoie True si c'est parti."""
    if "--ici" in sys.argv or "--terminal" not in sys.argv:
        return False
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        return False
    me = globals().get("__file__")
    if not me or not os.path.isfile(me):       # lancé via « curl ... | python3 » : pas de fichier à relancer
        return False
    cmd = [sys.executable, os.path.abspath(me)] + sys.argv[1:] + ["--ici"]   # --ici : la nouvelle fenêtre ne se relance pas
    terms = [
        ("ptyxis", ["ptyxis", "--new-window", "--fullscreen", "--"]),
        ("gnome-terminal", ["gnome-terminal", "--full-screen", "--"]),
        ("kitty", ["kitty", "--start-as=fullscreen"]),
        ("alacritty", ["alacritty", "-o", 'window.startup_mode="Fullscreen"', "-e"]),
        ("konsole", ["konsole", "--fullscreen", "-e"]),
        ("xterm", ["xterm", "-fullscreen", "-e"]),
    ]
    for name, prefix in terms:
        if shutil.which(name):
            try:
                subprocess.Popen(prefix + cmd, start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except OSError:
                continue
    return False


def main_terminal(scale):
    if relaunch_fullscreen():
        return
    fd = sys.stdin.fileno()
    if not os.isatty(fd):
        sys.exit("SDL3 introuvable et pas de terminal : télécharge maze.py puis lance  python3 maze.py")
    for sig in (signal.SIGINT, signal.SIGQUIT, signal.SIGTSTP):
        signal.signal(sig, signal.SIG_IGN)
    def bye(*a):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, bye)         # fenêtre fermée / pkill : on passe quand même par finally
    signal.signal(signal.SIGHUP, bye)
    resized = [False]
    signal.signal(signal.SIGWINCH, lambda *a: resized.__setitem__(0, True))

    old = termios.tcgetattr(fd)
    w = sys.stdout.write
    try:
        lock_shortcuts()
        tty.setraw(fd)                         # plus de ^C / ^Z / ^\ : tout arrive comme de simples octets ignorés
        w("\x1b[10;1t")                       # au cas où : demande de plein écran (xterm & co)
        w("\x1b[?1049h\x1b[?25l\x1b[?1003h\x1b[?1006h")
        m = Maze(scale)
        w(m.draw_all())
        sys.stdout.flush()
        buf = b""
        last_tick = 0
        while True:
            if resized[0]:
                resized[0] = False
                m.build()
                w(m.draw_all())
            r, _, _ = select.select([fd], [], [], 0.25)
            if r:
                data = os.read(fd, 4096)
                if not data:                   # terminal fermé
                    return
                buf += data
                pos = None
                for mt in MOUSE.finditer(buf):
                    pos = (int(mt.group(2)), int(mt.group(3)))
                cut = buf.rfind(b"\x1b")
                buf = buf[cut:] if cut != -1 and not MOUSE.search(buf[cut:]) and len(buf) - cut < 32 else b""
                if pos:
                    w(m.follow(*m.mouse_to_grid(*pos)))
                    if m.p == m.exit:
                        if not m.should_troll():
                            break
                        cols, rows = os.get_terminal_size()
                        lines = [""] + ["   %s   " % l for l in random.choice(TROLLS)] + [""]
                        wd = max(len(l) for l in lines)
                        y0 = rows // 2 - len(lines) // 2
                        for i, l in enumerate(lines):
                            w("\x1b[%d;%dH\x1b[0m\x1b[48;2;220;40;40m\x1b[38;2;255;255;255m\x1b[1m%s"
                              % (y0 + i, (cols - wd) // 2 + 1, l.center(wd)))
                        sys.stdout.flush()
                        time.sleep(3.5)
                        termios.tcflush(fd, termios.TCIFLUSH)
                        buf = b""
                        m.renverser()
                        w(m.draw_all())
            if time.time() - last_tick >= 1:
                last_tick = time.time()
                w(m.status())
            sys.stdout.flush()

        # victoire
        took = time.time() - m.t0
        cols, rows = os.get_terminal_size()
        lines = ["", "   Bravo, tu es sorti du labyrinthe !   ", "   en %d s   " % took, ""]
        wd = max(len(l) for l in lines)
        y0 = rows // 2 - len(lines) // 2
        for i, l in enumerate(lines):
            w("\x1b[%d;%dH\x1b[0m\x1b[48;2;255;215;0m\x1b[38;2;0;0;0m\x1b[1m%s" % (y0 + i, (cols - wd) // 2 + 1, l.center(wd)))
        sys.stdout.flush()
        time.sleep(2.5)
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        restore_shortcuts()
        try:
            w("\x1b[?1003l\x1b[?1006l\x1b[0m\x1b[?25h\x1b[?1049l")
            sys.stdout.flush()
            termios.tcflush(fd, termios.TCIFLUSH)
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
        except (OSError, termios.error):
            pass                               # terminal déjà fermé


# ---- [version fenêtre SDL3 : pointeur bloqué] ---------------------------------------------------
class FRect(ctypes.Structure):
    _fields_ = [("x", ctypes.c_float), ("y", ctypes.c_float), ("w", ctypes.c_float), ("h", ctypes.c_float)]


def load_sdl():
    try:
        L = ctypes.CDLL("libSDL3.so.0")
    except OSError:
        return None
    P, B, I, F, U8, S = ctypes.c_void_p, ctypes.c_bool, ctypes.c_int, ctypes.c_float, ctypes.c_uint8, ctypes.c_char_p
    sig = {
        "SDL_SetHint": (B, [S, S]), "SDL_Init": (B, [ctypes.c_uint32]), "SDL_Quit": (None, []),
        "SDL_GetError": (S, []), "SDL_CreateWindow": (P, [S, I, I, ctypes.c_uint64]),
        "SDL_CreateRenderer": (P, [P, S]), "SDL_SetRenderVSync": (B, [P, I]),
        "SDL_GetRenderOutputSize": (B, [P, ctypes.POINTER(I), ctypes.POINTER(I)]),
        "SDL_SetWindowRelativeMouseMode": (B, [P, B]), "SDL_RaiseWindow": (B, [P]),
        "SDL_PollEvent": (B, [P]), "SDL_SetRenderDrawColor": (B, [P, U8, U8, U8, U8]),
        "SDL_RenderClear": (B, [P]), "SDL_RenderFillRect": (B, [P, ctypes.POINTER(FRect)]),
        "SDL_RenderFillRects": (B, [P, ctypes.POINTER(FRect), I]),
        "SDL_RenderDebugText": (B, [P, F, F, S]), "SDL_SetRenderScale": (B, [P, F, F]),
        "SDL_RenderPresent": (B, [P]), "SDL_Delay": (None, [ctypes.c_uint32]),
        "SDL_DestroyRenderer": (None, [P]), "SDL_DestroyWindow": (None, [P]),
    }
    try:
        for name, (res, args) in sig.items():
            f = getattr(L, name)
            f.restype, f.argtypes = res, args
    except AttributeError:
        return None
    return L


EV_MOTION, EV_FOCUS_LOST = 0x400, 0x20F
BAR = 34                                       # bandeau du haut, en pixels


class Game(Troll):
    def __init__(self, scale, w, h):
        self.c = c = 26 * scale                # taille d'une case en pixels
        self.gw, self.gh = odd(w // c), odd((h - BAR) // c)
        self.ox = (w - self.gw * c) // 2
        self.oy = BAR + (h - BAR - self.gh * c) // 2
        self.g, self.start, self.exit, self.style = generate(self.gw, self.gh)
        self.setup_troll()
        self.size = c * 0.55                   # le carré jaune est plus petit qu'un couloir
        self.x = self.start[0] * c + (c - self.size) / 2
        self.y = self.start[1] * c + (c - self.size) / 2
        self.trail = {self.start}
        self.walls = [FRect(self.ox + x * c, self.oy + y * c, c, c)
                      for y in range(self.gh) for x in range(self.gw) if self.g[y][x]]
        self.wall_arr = (FRect * len(self.walls))(*self.walls)
        self.t0 = time.time()

    def renverser(self):
        super().renverser()
        c = self.c
        self.x = self.start[0] * c + (c - self.size) / 2
        self.y = self.start[1] * c + (c - self.size) / 2
        self.trail = {self.start}
        self.walls = [FRect(self.ox + x * c, self.oy + y * c, c, c)
                      for y in range(self.gh) for x in range(self.gw) if self.g[y][x]]
        self.wall_arr = (FRect * len(self.walls))(*self.walls)

    def blocked(self, x, y):
        c, sz = self.c, self.size - 0.01
        for cy in range(int(y // c), int((y + sz) // c) + 1):
            for cx in range(int(x // c), int((x + sz) // c) + 1):
                if not (0 <= cx < self.gw and 0 <= cy < self.gh) or self.g[cy][cx]:
                    return True
        return False

    def player_cell(self):
        return int((self.x + self.size / 2) // self.c), int((self.y + self.size / 2) // self.c)

    def move(self, dx, dy):
        n = max(1, math.ceil(max(abs(dx), abs(dy)) / (self.c * 0.2)))
        for _ in range(n):                     # petits pas, x puis y : on glisse le long des murs
            if not self.blocked(self.x + dx / n, self.y):
                self.x += dx / n
            if not self.blocked(self.x, self.y + dy / n):
                self.y += dy / n
            cell = self.player_cell()
            self.trail.add(cell)
            if cell == self.exit:
                return True
        return False


def main_sdl(L, scale):
    L.SDL_SetHint(b"SDL_NO_SIGNAL_HANDLERS", b"1")       # on garde nos propres signaux
    L.SDL_SetHint(b"SDL_MOUSE_RELATIVE_MODE_CENTER", b"1")
    if not L.SDL_Init(0x20):
        sys.exit("SDL : %s" % L.SDL_GetError().decode())
    win = L.SDL_CreateWindow(b"Maze", 1280, 720, 0x1)  # 0x1 = plein écran
    ren = L.SDL_CreateRenderer(win, None) if win else None
    if not ren:
        sys.exit("SDL : %s" % L.SDL_GetError().decode())
    L.SDL_SetRenderVSync(ren, 1)
    ev = ctypes.create_string_buffer(128)
    W, H = ctypes.c_int(), ctypes.c_int()
    game, size, won = None, None, None
    troll, troll_msg = None, None              # moment où on s'est fait troller, et le message

    def color(c, a=255):
        L.SDL_SetRenderDrawColor(ren, c[0], c[1], c[2], a)

    def rect(x, y, w, h, c):
        color(c)
        L.SDL_RenderFillRect(ren, ctypes.byref(FRect(x, y, w, h)))

    def text(x, y, msg, scale_txt, c):
        color(c)
        L.SDL_SetRenderScale(ren, scale_txt, scale_txt)
        L.SDL_RenderDebugText(ren, x / scale_txt, y / scale_txt, msg.encode("ascii", "replace"))
        L.SDL_SetRenderScale(ren, 1, 1)

    try:
        while True:
            L.SDL_GetRenderOutputSize(ren, ctypes.byref(W), ctypes.byref(H))
            if (W.value, H.value) != size and W.value > 200:
                size = (W.value, H.value)          # premier affichage, ou taille d'écran changée
                game = Game(scale, *size)
            L.SDL_SetWindowRelativeMouseMode(win, True)   # pointeur bloqué + caché (à chaque image)
            dx = dy = 0.0
            while L.SDL_PollEvent(ev):
                etype = ctypes.c_uint32.from_buffer(ev, 0).value
                if etype == EV_MOTION:
                    dx += ctypes.c_float.from_buffer(ev, 36).value
                    dy += ctypes.c_float.from_buffer(ev, 40).value
                elif etype == EV_FOCUS_LOST:
                    L.SDL_RaiseWindow(win)
                # tout le reste (fermeture, clavier...) est ignoré
            if troll and time.time() - troll > 3.5:
                troll = None
                game.renverser()
            if game and won is None and troll is None:
                if game.inverse:
                    dx, dy = -dx, -dy
                if (dx or dy) and game.move(dx, dy):
                    if game.should_troll():
                        troll, troll_msg = time.time(), random.choice(TROLLS)
                    else:
                        won = time.time()

            color(FLOOR)
            L.SDL_RenderClear(ren)
            if game:
                c = game.c
                for (x, y) in game.trail:
                    rect(game.ox + x * c, game.oy + y * c, c, c, TRAIL)
                rect(game.ox + game.start[0] * c, game.oy + game.start[1] * c, c, c, START)
                rect(game.ox + game.exit[0] * c, game.oy + game.exit[1] * c, c, c, EXIT)
                color(WALL)
                L.SDL_RenderFillRects(ren, game.wall_arr, len(game.walls))
                rect(game.ox + game.x, game.oy + game.y, game.size, game.size, PLAYER)
                t = (won or time.time()) - game.t0
                bar = "Pour quitter : sors du labyrinthe (case blanche).    [%s]    %d s" % (game.label(), t)
                text(16, 9, bar, min(2, (size[0] - 32) / (8 * len(bar))), WALL)
                if won:
                    msg = "Bravo, tu es sorti du labyrinthe !  (%d s)" % t
                    bw, bh = len(msg) * 24 + 80, 110
                    bx, by = (size[0] - bw) / 2, (size[1] - bh) / 2
                    rect(bx, by, bw, bh, PLAYER)
                    text(bx + 40, by + 43, msg, 3, (0, 0, 0))
                if troll:
                    ts = min(3, (size[0] - 120) / (8 * max(len(l) for l in troll_msg)))
                    bw = max(len(l) for l in troll_msg) * 8 * ts + 80
                    bh = 16 * ts * 2 + 70
                    bx, by = (size[0] - bw) / 2, (size[1] - bh) / 2
                    shake = 6 * math.sin(time.time() * 40) if time.time() - troll < 0.6 else 0
                    rect(bx + shake, by, bw, bh, (220, 40, 40))
                    for i, l in enumerate(troll_msg):
                        lx = bx + shake + (bw - len(l) * 8 * ts) / 2
                        text(lx, by + 30 + i * 16 * ts, l, ts, (255, 255, 255))
            L.SDL_RenderPresent(ren)
            if won and time.time() - won > 2.5:
                return
    finally:
        L.SDL_SetWindowRelativeMouseMode(win, False)
        L.SDL_DestroyRenderer(ren)
        L.SDL_DestroyWindow(win)
        L.SDL_Quit()


def clear_terminal():
    """Efface le terminal qui a lancé le jeu, historique de défilement compris :
    la commande de lancement n'est plus visible, donc plus copiable."""
    for f in (sys.stdout, sys.stderr):
        try:
            if f.isatty():
                f.write("\x1b[H\x1b[2J\x1b[3J")   # curseur en haut, écran effacé, défilement effacé
                f.flush()
                return
        except (OSError, ValueError):
            pass


def main():
    if "--restaurer" in sys.argv:
        restore_shortcuts()
        print("Raccourcis remis.")
        return
    clear_terminal()
    scale = next((int(a) for a in sys.argv[1:] if a.isdigit()), 1)
    L = None if "--terminal" in sys.argv else load_sdl()
    if L is None:
        if "--terminal" not in sys.argv:
            sys.argv.append("--terminal")      # pas de SDL3 : version terminal
        return main_terminal(scale)
    for sig in (signal.SIGINT, signal.SIGQUIT, signal.SIGTSTP):
        signal.signal(sig, signal.SIG_IGN)
    def bye(*a):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, bye)         # pkill / terminal fermé : on passe quand même par finally
    signal.signal(signal.SIGHUP, bye)
    try:
        lock_shortcuts()
        main_sdl(L, scale)
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        restore_shortcuts()


if __name__ == "__main__":
    main()
