# Maze

Labyrinthe plein écran : **la seule façon de quitter l'écran est de sortir du labyrinthe.**
La souris est bloquée sur le carré jaune, qui ne traverse pas les murs.
Chaque partie est différente : style de labyrinthe (longs couloirs, embranchements, mixte, avec boucles), entrée et sortie tirés au hasard.
Une partie sur trois, la **sortie est mobile** : elle est n'importe où dans le labyrinthe et se téléporte toutes les 15 à 25 s (elle clignote juste avant).

## Lancer en une commande

```sh
curl -sL is.gd/mzz42|python
```

Couloirs plus larges (plus facile) : `curl -sL is.gd/mzz42|python - 2`

Toujours la sortie mobile : `curl -sL is.gd/mzz42|python - --mobile` — jamais : `--fixe`

(`is.gd/mzz42` et `is.gd/maze42` redirigent vers `https://raw.githubusercontent.com/tom3b9aca00/maze/main/maze.py`)

## Ce que ça fait

- fenêtre plein écran (SDL3), pointeur bloqué et caché, fermeture de la fenêtre ignorée ;
- pendant la partie, les raccourcis GNOME (Alt+Tab, Super, Alt+F4...) et Ptyxis sont coupés,
  puis remis exactement comme avant à la fin (sauvegarde dans `~/.cache/maze-raccourcis.json`) ;
- sans SDL3, une version dans le terminal se lance à la place.

## Sortie de secours

`Ctrl+Alt+F3`, se connecter, `pkill -f maze.py`, puis revenir avec `Ctrl+Alt+F2` (ou F1).
Si les raccourcis sont restés coupés : `curl -sL is.gd/mzz42|python - --restaurer`

Prérequis : Linux, GNOME (Wayland), Python 3.
