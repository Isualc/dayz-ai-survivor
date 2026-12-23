// IsuSurvivor — JSON-Protokollklassen fuer die File-Bridge.
// Serialisiert/deserialisiert mit dem Vanilla-JsonFileLoader.
// Schema-Doku: docs/protocol.md im Projekt-Repo.

// Krankheits-Zustand des NPC. agents traegt NUR Erreger ueber der
// Melde-Schwelle (Name -> Agent-Count), sick = mindestens einer drueber.
// Der Python-Leser ist tolerant: fehlende/leere Felder werden ignoriert.
class IsuDiseaseInfo
{
	ref map<string, int> agents;   // "cholera" | "salmonella" | "influenza" | "wound" | "brain"
	bool sick;

	void IsuDiseaseInfo()
	{
		agents = new map<string, int>();
	}
}

// Welt-Zustand (Zeit/Wetter), einmal pro Tick aus Engine-Werten gefuellt.
class IsuWorldState
{
	string map_id;  // Engine world name
	float size_m;   // Terrain edge length in metres
	string time;    // In-Game-Uhrzeit "HH:MM"
	string sun;     // "dawn" | "day" | "dusk" | "night" (Heuristik nach Jahreszeit)
	float rain;     // 0..1 (WeatherPhenomenon.GetActual)
	float fog;      // 0..1
	float wind;     // Windgeschwindigkeit in m/s
	float temp_c;   // Umgebungstemperatur am NPC in Grad C (Environment)
}

class IsuNpcState
{
	bool br_mode;          // No shared foraging information in Battle Royale
	bool spawned;
	bool alive;
	string classname;
	float pos_x;
	float pos_y;
	float pos_z;
	float heading;
	float health;          // GlobalHealth/Health, 0..100
	float blood;           // GlobalHealth/Blood, 0..5000
	float water;           // PlayerStat Water, ca. 0..5000
	float energy;          // PlayerStat Energy, 0..5000
	float stomach_volume;  // Mageninhalt gesamt (PlayerStomach.GetStomachVolume)
	int cargo_total;       // Rasterfelder der direkt getragenen Kleidung inkl. Rucksack
	int cargo_free;        // Summe freier Felder, nicht zwingend zusammenhaengend
	float heat_comfort;    // Waerme -1..+1 (unter ca. -0.5 friert er ernsthaft)
	float wet;             // Naesse 0..1 (PlayerStat WET, Vanilla kennt nur 0/1)
	string in_hands;       // Classname des Items in der Hand, leer = nichts
	bool fighting;         // eAI-Kampf-FSM aktiv UND Ziel ist kein Item (Expansion
	                       // nutzt die Fighting-FSM auch zum Ansteuern von Loot)
	string name;           // Anzeigename des Survivors (Chat-Absender)
	bool following;        // folgt gerade einem Spieler (Gruppenbeitritt)
	bool unconscious;      // bewusstlos (Schock) - liegt und kann nicht handeln
	bool in_vehicle;       // sitzt in einem Fahrzeug (Bewegungsbefehle gesperrt)
	bool bleeding;         // aktive Blutungsquelle(n) - unbehandelt tödlich
	int auto_bandages;     // Reflex-Selbstverbände seit Start (run_agent meldet den Verbrauch)
	int shots;             // Schuesse DIESES Koerpers seit Spawn (modded Weapon_Base.EEFired);
	                       // ein Respawn startet wieder bei 0
	string last_shot_weapon; // Classname der zuletzt abgefeuerten Waffe, leer = noch kein Schuss
	ref IsuDiseaseInfo disease;

	void IsuNpcState()
	{
		disease = new IsuDiseaseInfo();
	}
}

class IsuItemInfo
{
	string classname;
	string kind;       // "food" | "drink" | "firearm" | "ammo" | "clothing" | "other"
	float quantity;
	float health;
	int food_stage;    // FoodStageType: 0 unknown, 1 raw, 2 baked, 3 boiled, 4 dried, 5 burned, 6 rotten
	int liquid_type;   // Vanilla LIQUID_* (0 for non-liquid items)
	bool liquid_safe;  // Known potable liquid, no infection agents, not frozen
	bool frozen;
	float temperature; // Item temperature in Celsius
	bool food_safe;   // Safe food according to current stage, agents and temperature
	bool is_sealed;    // Closed can: quantity can be zero until opened
	bool can_refill;   // Safe container with free space, usable at a well
	bool shareable;    // Directly consumable loose cargo. Reserves checked on handoff.
	int agents;        // Edible_Base agent bitmask, preserved for inventory restore
	bool in_hands;
	string parent;     // Classname des Tragers, wenn das Item an etwas steckt
	                   // (z.B. Magazin IN der Waffe) - sonst leer
	bool worn;         // am Koerper getragen (Kleidungs-/Schulter-Slot),
	                   // nicht Hand, nicht Cargo
	float warmth;      // nur kind=="clothing": heatIsolation aus der Config (0..1)
	int cargo_size;    // nur kind=="clothing": Stauraum in Slots (Breite*Hoehe), 0 = keiner
	string slot;       // nur kind=="clothing": Koerper-Slot (Body/Legs/Feet/
	                   // Headgear/Gloves/Vest/Back/Shoulder ...)
}

class IsuCommandStatus
{
	string id;
	string action;
	string status;          // "idle" | "running" | "done" | "failed"
	string detail;          // Fehlergrund bei "failed"
	float dist_to_target;   // nur bei move_to sinnvoll
}

// Neben-Befehl: Sofort-Aktionen (say/intent/ping, ausserdem bubble und
// say_voice), die waehrend eines laufenden Hauptbefehls ankommen, laufen
// NICHT ueber den Hauptslot (sonst verdraengten sie z.B. ein Reise-Segment)
// und melden ihr Ergebnis hier. id bleibt leer, solange noch kein
// Neben-Befehl lief.
class IsuSideCommand
{
	string id;
	string action;
	string status;          // "done" | "failed"
	string detail;
}

class IsuEntityInfo
{
	string kind;        // player | ai | infected | corpse | animal | item |
	                    // vehicle | water | fire | fire_burning | tent
	string tent_state;  // packed | closed | open | shelter | unknown
	bool needs_drink;   // Nearby registered ally only, same check as share_supply
	bool needs_food;
	bool cargo_checked; // tent: direct cargo measured in reach, without attachments
	string classname;
	string name;        // Spielername bei kind=="player", sonst leer
	float x;
	float y;
	float z;
	float distance;
	int cargo;          // Anzahl Items IM Objekt (Rucksack, Kleidung, Leiche...)
	string item_kind;   // nur bei kind=="item": firearm | ammo | attachment |
	                    // clothing | food | drink | medical | other
	// Loses Loot: dieselben Verbrauchsmerkmale wie im Inventar.
	float health;
	float quantity;
	int food_stage;
	bool food_safe;
	bool liquid_safe;
	bool frozen;
	bool is_sealed;
	string near;        // bei kind=="item": Name eines KI-Survivors <2 m -
	                    // wahrscheinlich dessen frische Ablage, nicht freies Loot
	float warmth;       // nur item_kind=="clothing": heatIsolation (0..1)
	int cargo_size;     // nur item_kind=="clothing": Stauraum in Slots
	string slot;        // nur item_kind=="clothing": Koerper-Slot
	bool harvestable;   // only kind=="garden": at least one mature crop
}

class IsuChatMsg
{
	int id;             // monoton steigend, fuer Dedup im Daemon
	int channel;
	string sender;
	string text;
	float uptime;       // Serverlaufzeit in Sekunden beim Empfang
}

class IsuState
{
	int seq;                // monoton steigend pro Tick
	float uptime;           // Serverlaufzeit in Sekunden
	string bridge_version;
	ref IsuNpcState npc;
	ref IsuWorldState world;
	ref IsuCommandStatus command;
	ref IsuSideCommand side_command;      // letzter Neben-Befehl (siehe IsuSideCommand)
	ref array<ref IsuItemInfo> inventory;
	ref array<ref IsuEntityInfo> nearby;
	ref array<ref IsuChatMsg> chat;       // Ringpuffer der letzten Nachrichten
	ref array<string> errors;             // Bridge-Fehlermeldungen (Ringpuffer)

	void IsuState()
	{
		npc = new IsuNpcState();
		world = new IsuWorldState();
		command = new IsuCommandStatus();
		side_command = new IsuSideCommand();
		inventory = new array<ref IsuItemInfo>();
		nearby = new array<ref IsuEntityInfo>();
		chat = new array<ref IsuChatMsg>();
		errors = new array<string>();
	}
}

class IsuCommand
{
	ref IsuItemInfo restored_item; // Only for restoring saved consumables with give_item
	string expected_id; // Automatic action only if this command still owns an idle slot
	string id;          // eindeutig, vom Daemon vergeben
	string action;      // ping | spawn | move_to | stop | despawn | pickup | eat |
	                    // drink | share_supply | equip_best | engage | flee | adopt_nearest |
	                    // teleport_player | spawn_item | spawn_infected |
	                    // say | intent | follow | unfollow
	                    // (say/intent/ping/bubble/say_voice waehrend eines laufenden Befehls ->
	                    // Neben-Befehl, Ergebnis in state.side_command)
	float x;
	float y;            // y <= 0 bedeutet: SurfaceY automatisch ermitteln
	float z;
	string loadout;     // nur fuer "spawn", leer = HumanLoadout.json
	string text;        // generischer Parameter: Classname-Filter (pickup, spawn_item,
	                    // spawn_infected), Spielername (teleport_player),
	                    // "melee" (engage: Nahkampf-Lock)
	string faction;     // nur fuer "spawn": civilian (Default) | west | east |
	                    // insurgent | raiders - bestimmt Feind/Freund-Verhalten
	string br;          // nur fuer "spawn": "1" = Battle-Royale (Free-for-all,
	                    // jeder gegen jeden inkl. Spieler), sonst normal/coop.
	                    // String statt int: JsonFileLoader deserialisiert Strings
	                    // zuverlaessig (wie faction/text); int kam als 0 an.
	string target;      // treat_other: Patient. share_supply: registrierter NPC-Name
	string item;        // treat_other: Medizin. share_supply: food/drink, text = exakte Klasse
	float max_dist;     // nur fuer "find_water": Suchradius in m, <= 0 = Default 300
	float count;        // fill_container: max. neue ml (>0). spawn_infected: Anzahl 1..10.
	                    // float statt int aus demselben Grund wie br (JsonFileLoader).
}

class IsuCommandFile
{
	ref array<ref IsuCommand> commands;

	void IsuCommandFile()
	{
		commands = new array<ref IsuCommand>();
	}
}
