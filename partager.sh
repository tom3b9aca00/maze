#!/bin/sh
# Partage le labyrinthe dans le goinfre de CE poste.
# Ensuite, n'importe qui connecté sur ce poste peut lancer : /goinfre/<login>/maze/maze
set -e
SRC="$(dirname "$(readlink -f "$0")")"
G="/goinfre/$USER"
D="$G/maze"
mkdir -p "$G"
rm -rf "$D"
mkdir -p "$D"
cp "$SRC/maze.py" "$D/"
cat > "$D/maze" <<'EOS'
#!/bin/sh
DIR="$(dirname "$(readlink -f "$0")")"
PYTHONDONTWRITEBYTECODE=1 exec python3 "$DIR/maze.py" "$@"
EOS
chmod 711 "$G"
chmod -R a+rX "$D"
chmod 755 "$D/maze" "$D/maze.py"
echo "OK : partagé sur $(hostname)"
echo "Commande à donner :  $D/maze"
