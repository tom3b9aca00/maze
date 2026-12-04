# Maze

Labyrinthe plein écran : **la seule façon de quitter l'écran est de sortir du labyrinthe.**
La souris est bloquée sur le carré jaune, qui ne traverse pas les murs.

## Lancer en une commande

```sh
curl -fsSL https://raw.githubusercontent.com/GITHUB_USER/maze/main/maze.py -o /tmp/maze.py && python3 /tmp/maze.py
```

Couloirs plus larges (plus facile) : ajoute ` 2` à la fin.

## Ce que ça fait

- fenêtre plein écran (SDL3), pointeur bloqué et caché, fermeture de la fenêtre ignorée ;
- pendant la partie, les raccourcis GNOME (Alt+Tab, Super, Alt+F4...) et Ptyxis sont coupés,
  puis remis exactement comme avant à la fin (sauvegarde dans `~/.cache/maze-raccourcis.json`) ;
- sans SDL3, une version dans le terminal se lance à la place.

## Sortie de secours

`Ctrl+Alt+F3`, se connecter, `pkill -f maze.py`, puis revenir avec `Ctrl+Alt+F2` (ou F1).
Si les raccourcis sont restés coupés : `python3 /tmp/maze.py --restaurer`

Prérequis : Linux, GNOME (Wayland), Python 3.
