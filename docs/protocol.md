# IsuSurvivor File-Bridge — Protokoll 0.13.0

## Änderungen vom 13.12.2026

### Vorräte und Stauraum ab 0.13.0

`npc.cargo_total` und `npc.cargo_free` zählen die gesamten und freien
Rasterfelder der direkt getragenen Kleidung einschließlich Rucksack.
Freie Felder können verteilt sein. Ob ein Gegenstand hineinpasst, prüft DayZ.

`nearby[]` meldet bei registrierten, wachen Verbündeten in höchstens 12 m
`needs_food` und `needs_drink`. Nahrung fehlt bei Energie unter 2500 ohne
verzehrfertiges Stück mit mindestens 50 Einheiten. Trinkbedarf besteht bei
Wasser unter 2200 und weniger als 500 ml trinkbarem Vorrat. Battle Royale
ist von der Übergabe ausgeschlossen.

`inventory[].shareable` kennzeichnet sichere, lose Vorräte für eine mögliche
Übergabe. `share_supply` erwartet in `target` den NPC-Namen, in `item`
`food` oder `drink` und in `text` die exakte Gegenstandsklasse.
Die Mod prüft Bedarf, Reichweite und Reserven erneut. Sie verschiebt einen
ganzen Gegenstand direkt ins Inventar des Empfängers. Dem Geber bleiben
mindestens 150 Nahrungseinheiten bei Essensabgabe bzw. 500 ml bei
Getränkeabgabe sowie seine letzte geeignete nachfüllbare Flasche.
Fehlt Platz, bleibt der Gegenstand beim Geber.

Bei `fill_container` begrenzt ein positives `count` die **hinzugefügten**
Milliliter. Ohne diese Grenze füllt die Mod den Behälter ganz. Verbrauchte
Einwegartikel mit automatischer Löschung bei Menge null erscheinen nach
dem Wiederherstellen nicht erneut. Leere Mehrwegflaschen bleiben erhalten.

### Schutz laufender Aufträge

Mit `expected_id` kann die Routine einen Befehl an die zuletzt gelesene
`command.id` binden. Weicht die ID ab oder läuft der Hauptbefehl noch,
bleibt er bestehen. Die Ablehnung steht unter der neuen ID in
`side_command` mit `status=failed` und `detail="Auftrag geaendert"`.
Auch ohne `expected_id` darf `share_supply` keinen laufenden Auftrag verdrängen.

### Karte und Bewegung

`world.map_id` enthält den Namen der laufenden Karte
in Kleinbuchstaben, `world.size_m` ihre Kantenlänge in Metern. Für beide
Zielkoordinaten gilt `0 <= x < size_m` und `0 <= z < size_m`. Bei bekannter
Kartengröße lehnt die Bridge Laufziele außerhalb der Karte mit `failed` ab.
Die automatische Vorratssuche hält 8 m Abstand zum Kartenrand.

Norden entspricht +Z, Osten +X. Die MCP-Werkzeuge `move_to` und `travel_to`
prüfen optional `direction` gegen die Luftlinie ab der aktuellen Position.
`source="player"` erlaubt ein ausdrücklich vorgegebenes Spielerziel an
einem historischen Lagerpunkt. Beide Parameter verarbeitet der Daemon.
`regroup(player_name="Gruppe")` löst er vor dem Senden in einen aktuellen
Kameradennamen auf.

### Stoffwechsel

Neue NPCs starten mit 2600 Wasser und 2900 Energie.
Wo die entsprechenden DayZ-Modifikatoren fehlen, berechnet die Bridge den
Verbrauch abhängig von Bewegung, Füllstand und Wärme sowie Gesundheitsschäden
bei Mangel. DayZ übernimmt die Verdauung. Bei `npc.br_mode=true` entfallen
diese Startwerte, der zusätzliche Stoffwechsel und der Austausch von Fundorten.

### Fortsetzen nach einem Neustart

Der Daemon speichert in `last_inventory.json`
die Werte `vitals.water` und `vitals.energy`. Beim Wiederaufbau des Körpers
setzt der Launcher nach dem Inventar mit `restore_vitals` das Wasser über `x`
und die Energie über `z`. Null ist ein Messwert, `-1` lässt den jeweiligen Wert
unverändert. Nach einem Tod behält der neue Körper die Startwerte.

Bei Essen und Getränken übermittelt `give_item` den gespeicherten Zustand in
`restored_item`. Dessen `classname` muss zur erzeugten Klasse passen. Ohne
diesen Namen gelten wie bei alten Spielständen die Standardwerte. Der Daemon
sichert die Restmenge bzw. den Füllstand in `quantity` sowie `health`,
`food_stage`, `liquid_type`, `temperature`, `frozen`, `is_sealed`, `food_safe`,
`liquid_safe` und die Erregermaske `inventory[].agents`. Würde ein unsicherer
Vorrat dabei als sicher erscheinen, scheitert die Wiederherstellung dieses
Exemplars. `inventory[].can_refill` kennzeichnet geeignete Behälter mit
freiem Platz. `fill_container` prüft sie am Brunnen in höchstens 4 m erneut.

### Zelte und Feuerstellen

Bei `nearby[].kind=tent` meldet `tent_state`
`packed`, `closed`, `open`, `shelter` oder `unknown`. Nur `open` und
`shelter` eignen sich als Depot. Die Bridge zählt bis 3 m Entfernung die
direkt eingelagerten Gegenstände ohne Anbauteile. Nur bei `cargo_checked=true`
bedeutet `cargo=0` ein leeres Fach.

`fire` und `fire_burning` bezeichnen
reale, intakte Feuerstellen in der Welt. Platzierungsvorschauen und leere
Platzhalter bleiben unsichtbar. `light_fire` prüft die Feuerstelle in 3 m,
`cook` braucht ein brennendes Feuer in 4 m.

## Frühere Erweiterungen

**Erweiterung 0.11.1 vom 13.12.2026**

Für lose Gegenstände mit `nearby[].kind=item` meldet die Bridge `health`,
`quantity`, `frozen`, `food_stage`, `food_safe`, `liquid_safe` und `is_sealed`.
Die Verzehrmerkmale gelten nur für `item_kind=food` bzw. `drink`.
Auch `inventory[]` liefert `is_sealed`. Bei einer verschlossenen Konserve
kann die Engine bis zum Öffnen die Menge null melden. Nach der Aufnahme
prüft der NPC den neuen Inventarzustand. Ältere Snapshots ohne diese
Felder werden weiterhin verarbeitet.

**Erweiterung v0.9.0 (08.09.2026):** `inventory` enthaelt zusaetzlich
`food_stage` (Vanilla 0..6), `food_safe`, `liquid_type`, `liquid_safe`, `frozen`
und `temperature`. `food_safe`/`liquid_safe` beruecksichtigen Garzustand,
Kontamination und gefaehrliche Temperatur; sie ersetzen nicht Verfuegbarkeit,
Menge oder Reichweitenpruefung. Medikamente werden `kind=medical`.
`nearby.kind=garden` meldet `harvestable`. Neue Befehle:

- `harvest_crops`: erntet eine reife Pflanze in einem vorhandenen Garten in 3 m.
  Der Ertrag liegt danach am Boden und muss aufgehoben werden.
- `take_medicine`: `text` = exakte Klasse (`TetracyclineAntibiotics`,
  `CharcoalTablets`, `VitaminBottle`, `PainkillerTablets`, `ChelatingTablets`);
  verbraucht genau eine Dosis ueber die Vanilla-Consume-Methode.

`eat`/`drink`/`drink_well` sind portions- und magenbegrenzt. Unsichere Nahrung,
unsichere Getraenke und Selbstversorgung bei Bewusstlosigkeit werden abgelehnt.
Die Python-Routinen pruefen bei neuen Aktionen die Bridge-Version. Bestehende
Felder und Kommandos bleiben erhalten. [Upgrade-Details](survival_upgrade_2026-09-08.md).

## Mailbox-Semantik

Für jeden NPC verbinden zwei JSON-Dateien im Serverprofil die Mod mit dem Daemon.

```
<DayZServer>\profiles\IsuSurvivor\
    state_<id>.json      Mod -> Daemon
    commands_<id>.json   Daemon -> Mod
```

1. Der Daemon schreibt `commands_<id>.json` nur, wenn die Datei **nicht existiert** (atomar über `.tmp` und `os.replace`).
2. Die Mod liest die Datei im nächsten Tick, löscht sie sofort und führt die Befehle der Reihe nach aus.
3. Ergebnisse erscheinen in `state_<id>.json` unter `command`, zugeordnet über die Befehls-ID `id`.
4. Ein neuer Hauptbefehl verdrängt einen laufenden. Währenddessen melden `say`, `intent`, `ping`, `bubble` und `say_voice` ihr Ergebnis separat unter `side_command`.

Die Mod schreibt die Zustandsdatei direkt. Bei einem Lesefehler versucht der Daemon es kurz darauf erneut.

## `state_<id>.json`

```json
{
  "seq": 1234,
  "uptime": 567.0,
  "bridge_version": "0.13.0",
  "world": { "map_id": "chernarusplus", "size_m": 15360.0 },
  "npc": {
    "br_mode": false,
    "spawned": true,
    "alive": true,
    "classname": "eAI_SurvivorF_Linda",
    "pos_x": 4525.0, "pos_y": 12.3, "pos_z": 2470.0,
    "heading": 90.0,
    "health": 100.0,
    "blood": 5000.0,
    "water": 3000.0,
    "energy": 4000.0,
    "stomach_volume": 120.0,
    "cargo_total": 20,
    "cargo_free": 16,
    "in_hands": "AKM",
    "fighting": false
  },
  "inventory": [
    { "classname": "Apple", "kind": "food", "quantity": 125.0,
      "health": 100.0, "in_hands": false, "agents": 0, "food_safe": true,
      "shareable": true },
    { "classname": "QuiltedJacket_Blue", "kind": "clothing", "quantity": 0.0,
      "health": 95.0, "in_hands": false, "worn": true,
      "warmth": 0.85, "cargo_size": 20, "slot": "Body" }
  ],
  "command": {
    "id": "a1b2c3d4e5f6",
    "action": "move_to",
    "status": "running",
    "detail": "",
    "dist_to_target": 42.5
  },
  "nearby": [
    { "kind": "tent", "classname": "MediumTent", "tent_state": "open",
      "x": 4527.0, "y": 12.3, "z": 2470.0, "distance": 2.0,
      "cargo_checked": true, "cargo": 0 },
    { "kind": "player", "classname": "SurvivorM_Boris", "name": "Clausi",
      "x": 4530.0, "y": 12.0, "z": 2468.0, "distance": 5.4 }
  ],
  "chat": [
    { "id": 3, "channel": 0, "sender": "Clausi", "text": "hallo bot", "uptime": 555.0 }
  ],
  "errors": []
}
```

- `command.status`: `idle` → noch nie ein Befehl | `running` | `done` | `failed` (Grund in `detail`)
- `inventory[].worn`: am Körper getragen (Kleidungs-/Schulter-Slot, nicht Hand, nicht Cargo). `warmth`/`cargo_size`/`slot` liefert die Mod nur für `kind=="clothing"` aus der Item-Config (heatIsolation, Cargo-Slots Breite×Höhe, erster inventorySlot) — Grundlage für `dress_best`. Boden-Kleidung (`nearby` mit `item_kind=="clothing"`) trägt dieselben drei Felder.
- `nearby.kind` umfasst unter anderem `player`, `ai`, `infected`, `animal`, `vehicle` und `item`. Der Radius beträgt 100 m, für lose Gegenstände und Gärten 40 m. Es gibt höchstens 30 lose Gegenstände und insgesamt 40 Einträge.
- `chat`: Ringpuffer der letzten 30 Nachrichten. `id` ist monoton, der Daemon dedupliziert darüber.
- `errors`: Ringpuffer der letzten 10 Bridge-Fehler.

## `commands_<id>.json`

```json
{
  "commands": [
    { "id": "a1b2c3d4e5f6", "action": "pickup",
      "x": 0.0, "y": 0.0, "z": 0.0, "loadout": "", "text": "Apple" }
  ]
}
```

Bei `y <= 0` ermittelt die Mod die Bodenhöhe selbst. `text` enthält je nach Aktion einen Klassennamenfilter oder Spielernamen. `restored_item` ist optional und nur für `give_item` vorgesehen.

### Aktionen v0.2

| action | Parameter | Wirkung | Endstatus |
|---|---|---|---|
| `ping` | — | Lebenszeichen | sofort `done` |
| `spawn` | `x`, `z`, (`y`), (`loadout`) | Spawnt eAI-Survivor (Fraktion Civilian, default `HumanLoadout.json`) | `done` / `failed` |
| `move_to` | `x`, `z`, (`y`) | Wegpunkt, Verhalten ONCE | `running` → `done` < 3 m; `failed` bei 45 s ohne Fortschritt / 600 s |
| `stop` | — | Wegpunkte löschen, HALT, Tempo normal | `done` |
| `despawn` | — | NPC entfernen | `done` / `failed` |
| `pickup` | (`text` = Classname-Filter) | Nächstes Bodenitem (50 m): hinlaufen + `eAI_TakeItemToInventory` | `running` → `done` (detail = Classname) |
| `eat` | optional `text` als Klassenfilter | Bis zu 150 Einheiten sichere Nahrung verzehren. Bei Konserven kann der erste Aufruf nur die Dose öffnen. | `done` / `failed` |
| `drink` | optional `text` als Klassenfilter | Bis zu 150 Einheiten eines sicheren Getränks trinken | `done` / `failed` |
| `equip_best` | — | Erste Feuerwaffe aus dem Inventar in die Hand | `done` / `failed` |
| `engage` | — | Nächster Infizierter (100 m): Target registrieren + hinlaufen, eAI kämpft ab kurzer Distanz selbst | `running` → `done` wenn Ziel tot; `failed` nach 180 s |
| `flee` | (`x`, `z` = wovon weg) | 150 m vom nächsten Infizierten (oder Koordinate) weg, Sprint | `running` → `done` / `failed` |
| `adopt_nearest` | — | Verwaiste lebende eAI übernehmen (nach Server-Restart) | `done` / `failed` |
| `teleport_player` | (`text` = Spielername) | Verbundenen Spieler neben den NPC teleportieren (Dev-Helfer) | `done` / `failed` |
| `spawn_item` | `text` = Classname, (`x`, `z`) | Item vor dem NPC oder an Koordinate spawnen (Dev-Helfer) | `done` / `failed` |
| `spawn_infected` | (`text`), (`x`, `z`) | Infizierten spawnen, default `ZmbM_HermitSkinny_Beige`, 25 m voraus (Dev-Helfer) | `done` / `failed` |
| `say` | `text` | Chat an Spieler in Rufweite (60 m) via engine-nativem `ChatMP` + Loopback ins eigene Chat-Log | `done` / `failed` |
| `follow` | (`text` = Spielername) | Gruppenbeitritt beim Spieler (näheste bei leerem Filter), eAI-Formation folgt automatisch. Endet bei eigener Bewegung (move_to/flee/engage/stop) | `done` / `failed` |
| `unfollow` | — | Zurück in die eigene Gruppe, stehenbleiben | `done` |

Seit v0.3 trägt `state.npc` zusätzlich `name` (Chat-Absendername, via `spawn.text` setzbar, Default "Viktor") und `following` (bool). `spawn.text` = Anzeigename des Survivors. Seit v0.4: `unconscious`, `in_vehicle` plus Befehle `unstick`, `vehicle_exit`, `give_item`, `drop`. Seit v0.5 (Survival-Tiefe): `drink_well`, `fill_container` (Brunnen in 4 m nötig, kind=water), `consume_item` (text+y, pile-bewusst über stackedUnit=pcs), `light_fire`, `cook` (brennendes Feuer in 4 m, gart alles Rohe), `build_fence_frame` (2x WoodenLog aus Inventar oder Boden in 5 m, experimentell); neue nearby-Kinds `water`, `fire`, `fire_burning`. Die Rezept-/Ketten-Logik (craft, cook_meal, drink_at_well, find_item, explore_step) lebt in `daemon/tactics.py`. Seit 08.09.2026 meldet `state.npc.auto_bandages` (int) die Selbstverbände des Blutungs-Reflexes der Mod (siehe `docs/behavior_fixes_20260908.md`); `equip`/`equip_best` finden ihr Ziel nach dem Expansion-Klon per Classname wieder statt "Equip-Ziel verschwunden" zu melden.

### Seit v0.8 (Welt & Medizin)

In `state_<id>.json` steht `world` neben `npc`. Der NPC meldet zusätzlich `wet` und `disease`.

```json
{
  "world": { "time": "14:30", "sun": "day", "rain": 0.2, "fog": 0.05, "wind": 4.3, "temp_c": 18.5 },
  "npc": { "wet": 0.0, "disease": { "agents": { "cholera": 180 }, "sick": true } }
}
```

- `world.time`: In-Game-Uhrzeit "HH:MM" (`GetWorld().GetDate`).
- `world.sun`: `dawn` | `day` | `dusk` | `night` — Heuristik nach Jahreszeit (Sommer ca. 5–21 Uhr, Übergangszeit 6–19, Winter 8–17), keine echte Sonnenstandsberechnung.
- `world.rain` / `world.fog`: 0..1 (`Weather.GetRain()/GetFog().GetActual()`), `world.wind` in m/s, `world.temp_c` = Umgebungstemperatur am NPC in °C (Environment, rechnet Höhe/Innenraum/Wärmequellen ein).
- `npc.wet`: 0..1 (Vanilla-Stat WET kennt nur 0/1).
- `npc.disease.agents`: NUR Erreger über der Melde-Schwelle (halbe Vanilla-Aktivierungsschwelle: cholera 125, salmonella 30, influenza 300, wound 50, brain 1000), Wert = Agent-Count. `sick` = mindestens ein Erreger drüber. Der Daemon liest tolerant: fehlender Block = gesund.

Neue Aktionen:

| action | Parameter | Wirkung | Endstatus |
|---|---|---|---|
| `find_water` | (`max_dist` = Suchradius m, Default 300) | Radiales Sampling (8 Richtungen, 25-m-Schritte) nach offenem Wasser (`SurfaceIsPond`/`SurfaceIsSea`); liefert den letzten LANDpunkt vor dem Wassertreffer, damit der NPC am Ufer steht statt zu schwimmen | `done` (detail = `x z pond\|sea`) / `failed` |
| `treat_other` | `target` = Name, `item` = Classname | Patient (Spieler oder Agent) in 3 m behandeln, Item wird aus dem NPC-Inventar verbraucht: BandageDressing/Rag = stärkste Blutungsquelle schließen, Splint = Beinbruch schienen, SalineBagIV/BloodBagIV = +500 Blut (Blutgruppen-Check bewusst weggelassen) | `done` / `failed` |

`spawn_infected` versteht jetzt zusätzlich `x`, `z` und `count` (1..10, hart gekappt): mit Koordinaten spawnen die Infizierten mit 5–10 m Streuung um den Punkt (detail = `<classname> x<n>` bei mehr als einem), ohne Koordinaten bleibt exakt das alte Verhalten (25 m voraus, 1 Stück). `count` und `max_dist` sind in der Mod float-Felder (der EnforceScript-JsonFileLoader deserialisiert ints unzuverlässig, siehe `IsuCommand.br`).

## Geplant für Phase 3+

MCP-Server im Daemon + Claude-Code-Session als Gehirn; `say` (Chat senden, braucht Client-RPC oder Expansion-Chat); gehörte Schüsse als Events; `loot_area` als komponierte Taktik im Daemon (Serie aus pickup); Basebuilding.
