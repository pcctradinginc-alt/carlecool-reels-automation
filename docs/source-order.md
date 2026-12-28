# Reihenfolge der Bildquellen

Vorgabe vom 26. Dezember: zuerst das eigene Archiv, dann Wikimedia, Prelinger, Europeana, NARA, DVIDS,
PeerTube und Openverse. Pixabay und Coverr nur, wenn der Clip wirklich gut ist. Die Reihenfolge steht an
einer Stelle: `carlecool/source_order.py`.

| Schritt | Was passiert |
|---|---|
| Eigene Szenen | dürfen jeden Platz füllen (`library.PRIVATE_SHARE`), höchstens zwei je Originalvideo, zehn Tage Sperre |
| Bibliothek | bereits geprüfte Archivclips in der Reihenfolge oben, danach guter Stock, schwacher Stock zuletzt |
| Archive | werden in dieser Reihenfolge durchsucht. „Zu wenig Material“ zählt nur eigene und Archivclips, Stock nicht mehr |
| Stock | nur für die Plätze, die danach frei sind (`free_places`). Es werden doppelt so viele Clips angesehen, wie Plätze frei sind, nie mehr als bisher |
| Regie (`_direct`) | schwacher Stock fliegt zuerst raus. Sind es dann noch zu viele Clips, geht die letzte Quelle der Liste zuerst, eigene Szenen zuletzt |

**Guter Stock** heißt: Bildqualität ab 0,50 und Regie-Bewertung ab 0,55. Am 26. Dezember lag die Hälfte der
1.212 Stockclips der Bibliothek bei der Bildqualität darüber, beides zusammen schaffte etwa jeder fünfte.
Ein Clip ohne Messwert gilt nicht als gut. Bei den gewünschten Einschüben der Regisseure (Flagge, Auto,
Freunde) zählt nur die Bildqualität, weil sie absichtlich nicht zum Thema gehören.

**Reserve:** Hätte das Reel ohne schwachen Stock zu wenige Clips (`needed_distinct` + 1), bleiben die besten
davon im Topf. Das steht dann in der Mail.

**Nachrücker:** Die Regie gibt überzählige Clips ab. Sortiert die Kohärenzprüfung danach zu ähnliche Bilder aus
und bleiben zu wenige übrig, rückt der beste überzählige Clip nach. Er muss Themen-, Szenen- und
Kohärenzprüfung genauso bestehen. Schwacher Stock steht ganz hinten in dieser Reihe, die Mail nennt ihn. Anlass war Lauf 52016392571: 13 eigene Laufszenen, am Ende 4 statt 5 Clips.

**Unverändert:** Lizenz-, Themen-, Text- und Qualitätsprüfungen, die monatlichen API-Budgets und die
Archivgrenzen der Regisseure. Der Sport-Regisseur lässt weiterhin keine Archivfilme zu, Woodkid höchstens 20 %.
Themen aus gemischten Archiven (Hip-Hop, Blur Club, Grace & Grit) nehmen wie bisher nur eigene Szenen.
