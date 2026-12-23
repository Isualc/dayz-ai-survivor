// IsuSurvivor — In-Game-Arena-Steuerung (Server-Seite).
//
// Das IsuVoice-Menue (Client, Taste Pos1/Home) schickt Befehle als RPC an
// den Server. Hier werden sie in arena_request.txt geschrieben; der
// arena_supervisor.py auf dem Host pollt die Datei und verwaltet die
// run_agent-Prozesse. Der Lagerpunkt (Zelt + Feuerstelle) wird direkt von
// der Mod umgesetzt (IsuBaseCamp).
//
// Wer Befehle geben darf, regelt IsuAdminList (Datei admins.txt). Ohne diese
// Datei bleibt alles offen wie im Solo-Setup.

// Muss zu den Konstanten in IsuVoice passen ("ISUA" / "ISUS" / "ISUC")
const int ISUSRV_RPC_ARENA_CMD = 0x49535541;
const int ISUSRV_RPC_ARENA_STATUS = 0x49535553;
const int ISUSRV_RPC_NPC_CMD = 0x49535543;   // Befehlsrad/Direkttasten -> Server
const int ISUSRV_RPC_UI_LANGUAGE_REQUEST = 0x4953554C;
const int ISUSRV_RPC_UI_LANGUAGE = 0x49535555;

// Admin-Whitelist für Menü und Befehlsrad, siehe IsuAdminList
const string ISUSRV_ADMIN_FILE = "$profile:IsuSurvivor/admins.txt";

// Ratenlimit pro Spieler für Menü-Befehle und Befehlsrad (Token-Bucket, siehe PlayerBase.IsuRateOk).
// Jeder Spieler hat einen Vorrat (Burst), der mit der Zeit nachläuft. Ist er leer, wird der Befehl
// verworfen. Die Zahlen liegen weit über dem, was ein Mensch im Spiel tippt:
//  - Befehlsrad und Direkttasten (Stopp, Hingehen, Folgen, Plündern, Item holen): ein Befehl ist ein
//    Tastendruck oder Radklick. Im Spiel sind das 1 bis 2 pro Sekunde, selbst beim Hämmern kommt ein
//    Mensch kaum über 8 bis 10. 10 am Stück fangen außerdem Netz-Ruckler ab (gestaute Befehle kommen
//    danach gebündelt an), 4 pro Sekunde auf Dauer tippt niemand.
//  - Arena-Menü: ARENA_CMD schicken nur START und STOPP, dazwischen liegt Nachdenken. 4 am Stück und
//    danach einer alle 2 s lässt jede Bedienung durch, bremst aber ein Skript, das Agenten im
//    Sekundentakt starten und stoppen würde (jeder Start kostet Token und Prozesse).
// Verworfene Befehle landen gesammelt im RPT (IsuRateStats), nicht einzeln.
const float ISU_RATE_NPC_BURST = 10.0;
const float ISU_RATE_NPC_PER_SEC = 4.0;
const float ISU_RATE_ARENA_BURST = 4.0;
const float ISU_RATE_ARENA_PER_SEC = 0.5;

// The launcher persists one language code. Read only this dedicated setting;
// client requests cannot change it or access another client's preferences.
class IsuServerUiLanguage
{
	static string GetLanguage()
	{
		FileHandle fh = OpenFile("$profile:IsuSurvivor/ui_language.txt", FileMode.READ);
		if (fh == 0)
			return "en";
		string language;
		FGets(fh, language);
		CloseFile(fh);
		language = language.Trim();
		language.ToLower();
		if (language == "de")
			return "de";
		return "en";
	}

	static void Reply(PlayerBase player, PlayerIdentity recipient)
	{
		Param1<string> language = new Param1<string>(GetLanguage());
		GetGame().RPCSingleParam(player, ISUSRV_RPC_UI_LANGUAGE, language, true, recipient);
	}
}

// Admin-Whitelist für das Arena-Menü (RPC ARENA_CMD) und auf Wunsch das Befehlsrad (RPC NPC_CMD).
//
// Datei: $profile:IsuSurvivor/admins.txt, eine Steam64-ID pro Zeile, alles ab '#' ist Kommentar.
// Optional eine Zeile "npc_commands = admins": dann ist auch das Befehlsrad Admins vorbehalten.
//
//   Datei fehlt -> nichts ändert sich. Menü und Befehlsrad stehen jedem offen (Solo-/LAN-Setup).
//   Datei da    -> Menü-Befehle nur von gelisteten IDs. Eine Datei ohne gültige ID sperrt das Menü
//                  für alle, ein Tippfehler öffnet also nie versehentlich etwas.
//
// Warum das Befehlsrad standardmäßig offen bleibt: es lenkt nur die vorhandenen Überlebenden
// (Stopp, Hingehen, Folgen, Plündern, Infizierte angreifen, Item holen). Es startet keine
// KI-Gehirne und kostet keine Token, es ist die Mitspieler-Funktion. Das Menü startet und stoppt
// Gehirne auf Kosten des Hosts und verlegt das Lager.
//
// Die Datei wird höchstens alle 3 s neu gelesen, Änderungen gelten ohne Server-Neustart.
// Der Abgleich läuft über PlayerIdentity.GetPlainId() (Steam64). Den Wert setzt der Server selbst
// aus der Steam-Authentifizierung, der Client kann ihn nicht beeinflussen.
class IsuAdminList
{
	protected static ref TStringArray s_Ids = new TStringArray();
	protected static bool s_Active = false;
	protected static bool s_NpcAdminsOnly = false;
	protected static bool s_TeleportAll = false;
	protected static int s_LoadedAt = -100000;
	protected static string s_LastState = "";

	// Erste Ziffernfolge einer Zeile. Überspringt BOM-Reste und Leerzeichen vor der ID
	// und ignoriert Text dahinter ("76561198012345678 Claus").
	protected static string FirstDigitRun(string text)
	{
		string digits = "0123456789";
		string run = "";
		bool started = false;
		for (int pos = 0; pos < text.Length(); pos++)
		{
			string ch = text.Get(pos);
			if (digits.IndexOf(ch) >= 0)
			{
				run = run + ch;
				started = true;
			}
			else if (started)
			{
				break;
			}
		}
		return run;
	}

	// admins.txt neu einlesen, höchstens alle 3 s.
	static void Refresh()
	{
		int now = GetGame().GetTime();
		if (now - s_LoadedAt < 3000)
			return;
		s_LoadedAt = now;

		if (!FileExist(ISUSRV_ADMIN_FILE))
		{
			s_Active = false;
			s_NpcAdminsOnly = false;
			s_TeleportAll = false;
			s_Ids.Clear();
			LogState();
			return;
		}

		FileHandle fh = OpenFile(ISUSRV_ADMIN_FILE, FileMode.READ);
		if (fh == 0)
		{
			// Datei da, aber gerade nicht lesbar (Editor hält sie offen?): bisherige Liste behalten.
			// Beim allerersten Lesen gilt die Whitelist mit leerer Liste, also gesperrt.
			s_Active = true;
			LogState();
			return;
		}

		TStringArray ids = new TStringArray();
		bool npcAdminsOnly = false;
		bool teleportAll = false;
		string line;
		while (FGets(fh, line) >= 0)
		{
			line.Replace("\r", "");
			int hashAt = line.IndexOf("#");
			if (hashAt >= 0)
				line = line.Substring(0, hashAt);
			line = line.Trim();
			if (line == "")
				continue;

			if (line.IndexOf("=") >= 0)
			{
				TStringArray kv = new TStringArray();
				line.Split("=", kv);
				if (kv.Count() >= 2)
				{
					string optKey = kv.Get(0).Trim();
					string optVal = kv.Get(1).Trim();
					optKey.ToLower();
					optVal.ToLower();
					// IndexOf statt ==: ein BOM vor der ersten Zeile soll die Option nicht verschlucken
					if (optKey.IndexOf("npc_commands") >= 0 && optVal == "admins")
						npcAdminsOnly = true;
					if (optKey.IndexOf("teleport") >= 0 && optVal == "all")
						teleportAll = true;
				}
				continue;
			}

			string adminId = FirstDigitRun(line);
			if (adminId.Length() >= 10 && ids.Find(adminId) < 0)
				ids.Insert(adminId);
		}
		CloseFile(fh);

		s_Ids = ids;
		s_Active = true;
		s_NpcAdminsOnly = npcAdminsOnly;
		s_TeleportAll = teleportAll;
		LogState();
	}

	// Zustand ins RPT schreiben, aber nur wenn er sich geändert hat.
	protected static void LogState()
	{
		string state = "keine admins.txt: Menü, Befehlsrad und Teleport für alle offen (Solo-Setup)";
		if (s_Active)
		{
			string wheel = "offen";
			if (s_NpcAdminsOnly)
				wheel = "nur Admins";
			string tele = "nur Admins";
			if (s_TeleportAll)
				tele = "offen";
			state = "admins.txt aktiv: " + s_Ids.Count().ToString() + " Admin-ID(s), Befehlsrad " + wheel + ", Teleport " + tele;
			// Typischer Fehler: Datei als UTF-16 gespeichert (PowerShell 5.1 'echo >'), dann ist keine ID lesbar
			if (s_Ids.Count() == 0)
				state = state + ". ACHTUNG: keine gültige Steam64-ID gelesen, das Menü ist für alle gesperrt. Datei als UTF-8 oder ANSI speichern, eine ID pro Zeile.";
		}
		if (state == s_LastState)
			return;
		s_LastState = state;
		Print("[IsuSurvivor] Admin-Liste: " + state);
	}

	static bool IsActive()
	{
		return s_Active;
	}

	static bool IsAdmin(PlayerIdentity who)
	{
		if (!who)
			return false;
		return s_Ids.Find(who.GetPlainId()) >= 0;
	}

	// Darf who im Arena-Menü Befehle geben (KI-Gehirne starten/stoppen, Lager verlegen)?
	static bool CanUseArena(PlayerIdentity who)
	{
		Refresh();
		if (!s_Active)
			return true;
		return IsAdmin(who);
	}

	// Darf who das Befehlsrad benutzen? Ohne "npc_commands = admins" ja, auch bei aktiver Whitelist.
	static bool CanUseNpcWheel(PlayerIdentity who)
	{
		Refresh();
		if (!s_Active)
			return true;
		if (!s_NpcAdminsOnly)
			return true;
		return IsAdmin(who);
	}

	// Darf who per "tp" zum Überlebenden teleportiert werden? Ohne admins.txt ja. Mit aktiver Datei nur
	// Admins, außer die Zeile "teleport = all" gibt es für alle frei. Grund: Der Teleport springt ohne
	// Kosten und Grenzen quer über die Karte, das ist auf einem öffentlichen Server ein Hebel für
	// Missbrauch. Er lässt sich aber mit einer Zeile für Freunde offen halten.
	static bool CanTeleport(PlayerIdentity who)
	{
		Refresh();
		if (!s_Active)
			return true;
		if (s_TeleportAll)
			return true;
		return IsAdmin(who);
	}

	// Bekommt who den Supervisor-Status samt Rundenkosten ins Menü gefunkt? Mit aktiver Datei nur Admins.
	static bool CanSeeArenaStatus(PlayerIdentity who)
	{
		Refresh();
		if (!s_Active)
			return true;
		return IsAdmin(who);
	}

	// "Name (SteamID)" für Logzeilen
	static string Describe(PlayerIdentity who)
	{
		if (!who)
			return "unbekannt";
		return who.GetName() + " (" + who.GetPlainId() + ")";
	}
}

// Sammelt die verworfenen Befehle je Absender (Ratenlimit, und Befehle an eine fremde Figur) und meldet sie
// gebündelt: höchstens eine RPT-Zeile pro Absender, Art und 5 s, mit der Anzahl, statt jeden Befehl einzeln.
// Alles static und ohne Verweis auf Spielerobjekte: Der Flush läuft auch, wenn der Spieler schon weg ist.
class IsuRateStats
{
	protected static ref map<string, int> s_Arena = new map<string, int>();
	protected static ref map<string, int> s_Npc = new map<string, int>();
	protected static ref map<string, int> s_Foreign = new map<string, int>();
	protected static ref map<string, string> s_Who = new map<string, string>();
	protected static bool s_FlushQueued = false;

	// kind 0 = Arena-Menü, 1 = Befehlsrad (beide wegen Ratenlimit), 2 = an eine fremde Figur adressiert.
	// who ist immer der Absender, also der, der gedrosselt oder gemeldet wird.
	static void Drop(PlayerIdentity who, int kind)
	{
		string key = "?";
		if (who)
			key = who.GetPlainId();
		s_Who.Set(key, IsuAdminList.Describe(who));

		int count = 0;
		if (kind == 0)
		{
			s_Arena.Find(key, count);
			s_Arena.Set(key, count + 1);
		}
		else if (kind == 1)
		{
			s_Npc.Find(key, count);
			s_Npc.Set(key, count + 1);
		}
		else
		{
			s_Foreign.Find(key, count);
			s_Foreign.Set(key, count + 1);
		}

		if (!s_FlushQueued)
		{
			s_FlushQueued = true;
			GetGame().GetCallQueue(CALL_CATEGORY_SYSTEM).CallLater(IsuRateStats.Flush, 5000, false);
		}
	}

	static void Flush()
	{
		s_FlushQueued = false;
		foreach (string flushKey, string flushWho : s_Who)
		{
			int arena = 0;
			int npc = 0;
			int foreignCount = 0;
			s_Arena.Find(flushKey, arena);
			s_Npc.Find(flushKey, npc);
			s_Foreign.Find(flushKey, foreignCount);
			string detail = "";
			if (npc > 0)
				detail = "Befehlsrad " + npc.ToString();
			if (arena > 0)
			{
				if (detail != "")
					detail = detail + ", ";
				detail = detail + "Arena-Menü " + arena.ToString();
			}
			if (detail != "")
				Print("[IsuSurvivor] Ratenlimit: " + flushWho + " hat zu viele Befehle gesendet, verworfen in den letzten 5 s: " + detail);
			if (foreignCount > 0)
				Print("[IsuSurvivor] Fremde Figur: " + flushWho + " hat in den letzten 5 s " + foreignCount.ToString() + " Befehle an eine Figur geschickt, die ihm nicht gehört, verworfen");
		}
		s_Arena.Clear();
		s_Npc.Clear();
		s_Foreign.Clear();
		s_Who.Clear();
	}
}

// Auswahl des Teleport-Ziels ohne Spielerobjekte (Namen und Freigaben als parallele Listen), damit die
// Entscheidung mit erfundenen Namenslisten prüfbar ist. wanted = Name aus der Anfrage, "" = Automatik.
//  - Mit Namen wird genau EIN Spieler betrachtet. Heißen mehrere gleich, gibt es keinen Teleport
//    ("ambiguous"): Ein Gast, der sich in den Namen des Hosts umbenennt und "tp" schreibt, darf nie dazu
//    führen, dass stattdessen der echte Host teleportiert wird. Nach einer Ablehnung wird nie zu einem
//    anderen Spieler weitergesucht.
//  - Ohne Namen (Automatik beim Agentenstart) gilt der erste Spieler, der teleportiert werden darf.
// Rückgabe: Index des Ziels oder -1. why: "ok", "none" (kein passender Spieler), "ambiguous", "denied"
// (der genannte Spieler darf nicht), "nobody" (Automatik: kein freigegebener Spieler verbunden).
// hit: Index des betrachteten Spielers (bei "denied" der Abgelehnte).
class IsuTpPick
{
	static int Pick(array<string> names, array<bool> allowed, string wanted, out string why, out int hit)
	{
		why = "none";
		hit = -1;

		if (wanted != "")
		{
			int matches = 0;
			for (int i = 0; i < names.Count(); i++)
			{
				if (names.Get(i) != wanted)
					continue;
				matches++;
				if (hit < 0)
					hit = i;
			}
			if (matches == 0)
				return -1;
			if (matches > 1)
			{
				why = "ambiguous";
				return -1;
			}
			if (!allowed.Get(hit))
			{
				why = "denied";
				return -1;
			}
			why = "ok";
			return hit;
		}

		bool anyone = false;
		for (int k = 0; k < names.Count(); k++)
		{
			anyone = true;
			if (allowed.Get(k))
			{
				hit = k;
				why = "ok";
				return k;
			}
		}
		if (anyone)
			why = "nobody";
		return -1;
	}
}

// Basislager der Agenten: Position kommt aus $profile:IsuSurvivor/camp.txt
// (zwei Zeilen: x, z), Default 4233.7/8512.2. Idempotentes Spawnen,
// Umzug per Menue ("Lager = meine Position").
class IsuBaseCamp
{
	static float s_X = 4233.7;
	static float s_Z = 8512.2;
	static bool s_Loaded = false;

	static void Load()
	{
		if (s_Loaded)
			return;
		s_Loaded = true;

		FileHandle fh = OpenFile("$profile:IsuSurvivor/camp.txt", FileMode.READ);
		if (fh == 0)
			return;
		string lineX;
		string lineZ;
		FGets(fh, lineX);
		FGets(fh, lineZ);
		CloseFile(fh);
		if (lineX != "" && lineZ != "")
		{
			s_X = lineX.ToFloat();
			s_Z = lineZ.ToFloat();
		}
	}

	static void Save()
	{
		FileHandle fh = OpenFile("$profile:IsuSurvivor/camp.txt", FileMode.WRITE);
		if (fh == 0)
			return;
		FPrintln(fh, s_X.ToString());
		FPrintln(fh, s_Z.ToString());
		CloseFile(fh);
	}

	// Zelt + Feuerstelle am aktuellen Punkt sicherstellen (spawnt nur Fehlendes)
	static void Ensure()
	{
		Load();

		vector tentPos = Vector(s_X, 0, s_Z);
		tentPos[1] = GetGame().SurfaceY(tentPos[0], tentPos[2]);
		vector firePos = Vector(s_X + 5.3, 0, s_Z - 4.2);
		firePos[1] = GetGame().SurfaceY(firePos[0], firePos[2]);

		bool hasTent = false;
		bool hasFire = false;

		array<Object> objects = new array<Object>();
		array<CargoBase> cargos = new array<CargoBase>();
		GetGame().GetObjectsAtPosition3D(tentPos, 30.0, objects, cargos);

		foreach (Object obj : objects)
		{
			if (obj.IsKindOf("LargeTent"))
				hasTent = true;
			if (obj.IsKindOf("Fireplace"))
				hasFire = true;
		}

		// PERSISTENZ: ECE_SETUP laesst die Central Economy das Objekt
		// registrieren und in storage_1 speichern - es ueberlebt damit den
		// Server-Neustart MIT Inhalt (wie ein vom Spieler aufgestelltes Zelt).
		// Nur ECE_PLACE_ON_SURFACE reichte NICHT (kein Persistenz-Bit -> Zelt
		// bekam die 45-s-Default-Lifetime und despawnte). ECE_NOLIFETIME und
		// ECE_DYNAMIC_PERSISTENCY duerfen NICHT gesetzt sein - die schalten die
		// Persistenz gerade aus. SetLifetime garantiert die volle Lebensdauer.
		int persistFlags = ECE_SETUP | ECE_UPDATEPATHGRAPH | ECE_CREATEPHYSICS | ECE_PLACE_ON_SURFACE;

		if (!hasTent)
		{
			Object tent = GetGame().CreateObjectEx("LargeTent", tentPos, persistFlags);
			ItemBase tentItem = ItemBase.Cast(tent);
			if (tentItem)
				tentItem.SetLifetime(3888000);   // 45 Tage statt 45 Sekunden
			if (tent)
				Print("[IsuSurvivor] Basislager: Militaerzelt PERSISTENT gespawnt bei " + tentPos.ToString());
		}
		if (!hasFire)
		{
			Object fire = GetGame().CreateObjectEx("Fireplace", firePos, persistFlags);
			ItemBase fireItem = ItemBase.Cast(fire);
			if (fireItem)
				fireItem.SetLifetime(3888000);
			if (fire)
				Print("[IsuSurvivor] Basislager: Feuerstelle PERSISTENT gespawnt bei " + firePos.ToString());
		}
	}

	// Lager umziehen: alte Camp-Objekte am bisherigen Punkt entfernen,
	// neuen Punkt speichern, neu aufbauen.
	static void Relocate(float x, float z)
	{
		Load();

		// Punkt UNVERAENDERT? Dann NICHT loeschen/neu bauen. Der normale Arena-
		// Start traegt immer "camp:DEFAULT" mit, also lief Relocate bei JEDEM
		// Start - und loeschte dabei das aus storage geladene, PERSISTIERTE Zelt
		// MIT NPC-Inhalt, nur um ein frisches leeres zu spawnen. Genau das war
		// "Zelt verschwindet trotz graceful shutdown". Bei gleichem Punkt nur das
		// Fehlende sicherstellen (Ensure ist idempotent), nichts loeschen.
		if (vector.Distance(Vector(s_X, 0, s_Z), Vector(x, 0, z)) < 1.0)
		{
			Ensure();
			return;
		}

		vector oldPos = Vector(s_X, 0, s_Z);
		oldPos[1] = GetGame().SurfaceY(oldPos[0], oldPos[2]);

		array<Object> objects = new array<Object>();
		array<CargoBase> cargos = new array<CargoBase>();
		GetGame().GetObjectsAtPosition3D(oldPos, 35.0, objects, cargos);

		foreach (Object obj : objects)
		{
			if (obj.IsKindOf("LargeTent") || obj.IsKindOf("Fireplace"))
				GetGame().ObjectDelete(obj);
		}

		s_X = x;
		s_Z = z;
		Save();
		Ensure();
		Print("[IsuSurvivor] Basislager umgezogen nach " + x.ToString() + "/" + z.ToString());
	}
}

// Befehls-Annahme vom Client-Menue
class IsuArenaControl
{
	static int s_Seq = 0;
	static int s_NpcSeq = 0;

	// Befehlsrad/Direkttasten (Spieler -> NPC). In 4_World angenommen (hier
	// funktioniert modded PlayerBase), an die Bridge in 5_Mission ueber eine
	// Datei weitergereicht (IsuBridge.TickNpcCommand liest sie) - denn nur
	// 5_Mission erreicht IsuBridge.OnPlayerNpcCommand.
	static void RelayNpcCommand(string line)
	{
		s_NpcSeq++;
		FileHandle fh = OpenFile("$profile:IsuSurvivor/npc_command.txt", FileMode.WRITE);
		if (fh != 0)
		{
			FPrintln(fh, s_NpcSeq.ToString());
			FPrintln(fh, line);
			CloseFile(fh);
		}
		Print("[IsuSurvivor] NPC-Befehl #" + s_NpcSeq.ToString() + ": " + line);
	}

	// Karten-Substitution des Lagerpunkts: Das Menue persistiert den
	// Chernarus-Default (4233.7/8512.2) und sendet ihn auf JEDER Karte mit.
	// Python (arena_supervisor.MAP_CAMPS) ersetzt ihn fuer Spawn und Briefing
	// durch den Karten-Punkt - das Zelt setzte die Mod bisher aber aus dem
	// ROHEN Wert (Befund 02.07.: Zelt stand auf Livonia bei den Chernarus-
	// Koordinaten, die NPCs hatten zwei "Lager"-Wahrheiten). Darum hier
	// DIESELBE Substitution. Die Tabelle MUSS mit MAP_CAMPS in
	// daemon/arena_supervisor.py uebereinstimmen (Konvention wie s_LangCodes).
	// Ein bewusst gesetzter eigener Punkt (weicht vom Default ab) bleibt.
	static vector MapDefaultCamp(float x, float z)
	{
		float dist = Math.AbsFloat(x - 4233.7) + Math.AbsFloat(z - 8512.2);
		if (dist >= 2.0)
			return Vector(x, 0, z);
		string world = g_Game.GetWorldName();
		world.ToLower();
		if (world.Contains("enoch"))
			return Vector(7900.0, 0, 6700.0);
		if (world.Contains("sakhal"))
			return Vector(7680.0, 0, 7800.0);
		if (world.Contains("nasdara"))
			return Vector(8528.0, 0, 8669.0);
		return Vector(x, 0, z);
	}

	static void HandleCommand(string cmd)
	{
		s_Seq++;

		FileHandle fh = OpenFile("$profile:IsuSurvivor/arena_request.txt", FileMode.WRITE);
		if (fh != 0)
		{
			FPrintln(fh, s_Seq.ToString());
			FPrintln(fh, cmd);
			CloseFile(fh);
		}
		Print("[IsuSurvivor] Arena-Befehl #" + s_Seq.ToString() + ": " + cmd);

		// Lagerpunkt wendet die Mod selbst an (camp:x,z im Befehl)
		array<string> parts = new array<string>();
		cmd.Split("|", parts);
		foreach (string part : parts)
		{
			if (part.IndexOf("camp:") != 0)
				continue;
			string coords = part.Substring(5, part.Length() - 5);
			array<string> xz = new array<string>();
			coords.Split(",", xz);
			if (xz.Count() == 2)
			{
				vector campPos = MapDefaultCamp(xz[0].ToFloat(), xz[1].ToFloat());
				IsuBaseCamp.Relocate(campPos[0], campPos[2]);
			}
		}
	}
}

modded class PlayerBase
{
	protected int m_IsuUiLanguageReplyAt = -2000;
	protected int m_IsuDenyReplyAt = -10000;
	// Ratenlimit (Token-Bucket): Vorrat und Zeitpunkt der letzten Auffüllung je Befehlsart
	protected float m_IsuNpcBudget = ISU_RATE_NPC_BURST;
	protected int m_IsuNpcBudgetAt = -1;
	protected float m_IsuArenaBudget = ISU_RATE_ARENA_BURST;
	protected int m_IsuArenaBudgetAt = -1;

	// true = der Befehl darf durch. kind 0 = Arena-Menü, 1 = Befehlsrad. Pro Spieler ein Vorrat
	// (Burst), der mit der Zeit nachläuft. Ein leerer Vorrat verwirft den Befehl ohne Antwort.
	protected bool IsuRateOk(int kind)
	{
		int rateNow = GetGame().GetTime();
		float burst = ISU_RATE_NPC_BURST;
		float perSec = ISU_RATE_NPC_PER_SEC;
		float budget = m_IsuNpcBudget;
		int lastAt = m_IsuNpcBudgetAt;
		if (kind == 0)
		{
			burst = ISU_RATE_ARENA_BURST;
			perSec = ISU_RATE_ARENA_PER_SEC;
			budget = m_IsuArenaBudget;
			lastAt = m_IsuArenaBudgetAt;
		}
		if (lastAt >= 0)
		{
			budget = budget + (rateNow - lastAt) * 0.001 * perSec;
			if (budget > burst)
				budget = burst;
		}
		bool allowed = false;
		if (budget >= 1.0)
		{
			budget = budget - 1.0;
			allowed = true;
		}
		if (kind == 0)
		{
			m_IsuArenaBudget = budget;
			m_IsuArenaBudgetAt = rateNow;
		}
		else
		{
			m_IsuNpcBudget = budget;
			m_IsuNpcBudgetAt = rateNow;
		}
		return allowed;
	}

	// Teleport-Anfrage abgelehnt (Aufruf aus IsuBridge.CmdTeleportPlayer): Logzeile plus Chat-Meldung
	// nur an diesen Spieler, höchstens alle 2 s.
	void IsuDenyTeleport()
	{
		int tpNow = GetGame().GetTime();
		if (tpNow - m_IsuDenyReplyAt < 2000)
			return;
		m_IsuDenyReplyAt = tpNow;

		PlayerIdentity tpIdentity = GetIdentity();
		Print("[IsuSurvivor] Teleport ABGELEHNT: " + IsuAdminList.Describe(tpIdentity) + " steht nicht in admins.txt (die Zeile teleport = all gibt ihn für alle frei)");

		string tpText = "[ISU] Teleporting to a survivor is restricted to admins on this server.";
		if (IsuServerUiLanguage.GetLanguage() == "de")
			tpText = "[ISU] Der Teleport zum Überlebenden ist auf diesem Server Admins vorbehalten.";
		MessageStatus(tpText);
	}

	// Abgelehnten Client-Befehl melden: Logzeile im RPT plus Rückmeldung an den Absender.
	// Höchstens alle 2 s pro Spieler, damit ein Spam-Client weder das Log noch sein eigenes
	// Netz flutet. Den Befehl selbst verwirft der Aufrufer in jedem Fall.
	protected void IsuDenyCommand(PlayerIdentity sender, string kind, string cmd, bool toMenuStatus)
	{
		int denyNow = GetGame().GetTime();
		if (denyNow - m_IsuDenyReplyAt < 2000)
			return;
		m_IsuDenyReplyAt = denyNow;

		string shown = cmd;
		if (shown.Length() > 80)
			shown = shown.Substring(0, 80) + "...";
		Print("[IsuSurvivor] " + kind + " ABGELEHNT: " + IsuAdminList.Describe(sender) + " steht nicht in admins.txt. Befehl: " + shown);

		if (!sender)
			return;
		bool german = (IsuServerUiLanguage.GetLanguage() == "de");
		if (toMenuStatus)
		{
			// "ERROR" färbt die Statuszeile des Menüs rot; die deutsche Oberfläche macht daraus FEHLER.
			string statusText = "ERROR: admins only";
			if (german)
				statusText = "ERROR: nur für Admins";
			Param1<string> reply = new Param1<string>(statusText);
			GetGame().RPCSingleParam(this, ISUSRV_RPC_ARENA_STATUS, reply, true, sender);
		}
		else
		{
			// Das Befehlsrad hat keine Statuszeile, also eine Chat-Meldung nur an diesen Spieler.
			string chatText = "[ISU] The command wheel is restricted to admins on this server.";
			if (german)
				chatText = "[ISU] Das Befehlsrad ist auf diesem Server Admins vorbehalten.";
			MessageStatus(chatText);
		}
	}

	override void OnRPC(PlayerIdentity sender, int rpc_type, ParamsReadContext ctx)
	{
		super.OnRPC(sender, rpc_type, ctx);

		// Nur auf dem Server verarbeiten
		if (!GetGame().IsDedicatedServer())
			return;

		if (rpc_type == ISUSRV_RPC_UI_LANGUAGE_REQUEST)
		{
			// Reply to the owning player only; a request is not an admin write.
			PlayerIdentity owner = GetIdentity();
			if (!sender || !owner || sender.GetId() != owner.GetId())
				return;
			Param1<int> languageRequest = new Param1<int>(0);
			if (!ctx.Read(languageRequest) || languageRequest.param1 != 1)
				return;
			int now = GetGame().GetTime();
			if (now - m_IsuUiLanguageReplyAt < 1000)
				return;
			m_IsuUiLanguageReplyAt = now;
			// Jeder Client fragt kurz nach dem Join: so steht der Zustand der Admin-Liste
			// schon früh im RPT, nicht erst beim ersten Menü-Befehl.
			IsuAdminList.Refresh();
			IsuServerUiLanguage.Reply(this, sender);
			return;
		}

		if (rpc_type == ISUSRV_RPC_ARENA_CMD || rpc_type == ISUSRV_RPC_NPC_CMD)
		{
			// Der echte Client schickt immer an die EIGENE Figur. Ein manipulierter Client könnte Befehle an
			// fremde Spieler- und NPC-Figuren adressieren: Das Ratenlimit läge dann je Figur (jede bekäme einen
			// eigenen Vorrat), und Meldungen an "this" landeten beim falschen Spieler. Gehört die Figur nicht
			// dem Absender, wird der Befehl still verworfen (nur gesammelt im RPT, siehe IsuRateStats).
			PlayerIdentity figureOwner = GetIdentity();
			if (!sender || !figureOwner || sender.GetId() != figureOwner.GetId())
			{
				IsuRateStats.Drop(sender, 2);
				return;
			}
		}

		if (rpc_type == ISUSRV_RPC_ARENA_CMD)
		{
			if (!IsuRateOk(0))
			{
				IsuRateStats.Drop(sender, 0);
				return;
			}
			Param1<string> data = new Param1<string>("");
			if (ctx.Read(data))
			{
				if (IsuAdminList.CanUseArena(sender))
				{
					// Bei aktiver Whitelist steht im Log, wer den Befehl gegeben hat.
					if (IsuAdminList.IsActive())
						Print("[IsuSurvivor] Arena-Befehl von " + IsuAdminList.Describe(sender) + " angenommen (Admin)");
					IsuArenaControl.HandleCommand(data.param1);
				}
				else
				{
					IsuDenyCommand(sender, "Arena-Befehl", data.param1, true);
				}
			}
		}
		else if (rpc_type == ISUSRV_RPC_NPC_CMD)
		{
			if (!IsuRateOk(1))
			{
				IsuRateStats.Drop(sender, 1);
				return;
			}
			Param1<string> npc = new Param1<string>("");
			if (ctx.Read(npc))
			{
				if (IsuAdminList.CanUseNpcWheel(sender))
					IsuArenaControl.RelayNpcCommand(npc.param1);
				else
					IsuDenyCommand(sender, "NPC-Befehl", npc.param1, false);
			}
		}
	}
}
