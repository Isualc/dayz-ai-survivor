// Client-side squad overview. One reusable native row per visible agent.
// RPC slots 0..3 identify colours, but slot 7 is shared by all other agents.
// Never use that slot as a row index. All data comes from IsuNametagStore.
class IsuSquadRow
{
	Widget root;
	ImageWidget chip;
	ImageWidget fill;
	TextWidget nameLabel;
	TextWidget distanceLabel;
	TextWidget actionLabel;
	TextWidget hpLabel;
	TextWidget intentLabel;
	float scale;
	string lastName;
	string lastSuffix;

	bool Create()
	{
		root = GetGame().GetWorkspace().CreateWidgets("IsuVoice/GUI/isu_squad_hud.layout");
		if (!root)
			return false;
		root.Show(false);
		chip = ImageWidget.Cast(root.FindAnyWidget("SqChip"));
		fill = ImageWidget.Cast(root.FindAnyWidget("SqHpFill"));
		nameLabel = TextWidget.Cast(root.FindAnyWidget("SqName"));
		distanceLabel = TextWidget.Cast(root.FindAnyWidget("SqDist"));
		actionLabel = TextWidget.Cast(root.FindAnyWidget("SqAct"));
		hpLabel = TextWidget.Cast(root.FindAnyWidget("SqHp"));
		intentLabel = TextWidget.Cast(root.FindAnyWidget("SqIntent"));
		if (!chip || !fill || !nameLabel || !distanceLabel || !actionLabel || !hpLabel || !intentLabel)
		{
			root.Unlink();
			root = null;
			return false;
		}
		scale = 0;
		return true;
	}

	// All children use relative positioning. Only the root and font sizes
	// need adjustment, even if DayZ pre-scaled the template when loading.
	void Fit(float px, float py, float width, float height, float factor)
	{
		if (scale != factor)
		{
			scale = factor;
			root.SetScreenSize(width * scale, height * scale);
			Widget child = root.GetChildren();
			while (child)
			{
				TextWidget text = TextWidget.Cast(child);
				if (text)
					text.SetTextExactSize(Math.Round(text.GetUserID() * scale));
				child = child.GetSibling();
			}
			lastName = "";
		}
		root.SetScreenPos(px, py);
		if (!root.IsVisible())
			root.Show(true);
	}

	void SetName(string value, string suffix)
	{
		if (value == lastName && suffix == lastSuffix)
			return;
		IsuCommandText.Fit(nameLabel, value, suffix);
		lastName = value;
		lastSuffix = suffix;
	}
}

class IsuSquadHud
{
	static ref IsuSquadHud s_Inst;
	const float PANEL_W = 360.0;
	const float ROW_H = 64.0;
	const float PITCH = 68.0;
	const float EDGE_MARGIN = 16.0;
	const int UPDATE_MS = 200;

	protected ref array<ref IsuSquadRow> m_Rows = new array<ref IsuSquadRow>();
	protected ref array<IsuAgentTag> m_Active = new array<IsuAgentTag>();
	protected ref array<Object> m_Actors = new array<Object>();
	protected int m_LastUpdate = -1;
	protected int m_LastMode = -1;

	static void Tick()
	{
		if (!s_Inst)
			s_Inst = new IsuSquadHud();
		s_Inst.Update();
	}

	static string ActionText(int actionId)
	{
		if (actionId == 0) return IsuUiText.Choose("fighting", "kämpft");
		if (actionId == 1) return IsuUiText.Choose("looting", "lootet");
		if (actionId == 2) return IsuUiText.Choose("following", "folgt");
		if (actionId == 3) return IsuUiText.Choose("moving", "geht");
		return IsuUiText.Choose("waiting", "wartet");
	}

	protected int SlotFor(IsuAgentTag tag)
	{
		if (tag.slot >= 0 && tag.slot <= 3)
			return tag.slot;
		int byName = IsuArenaMenu.s_Names.Find(tag.name);
		if (byName >= 0)
			return byName;
		return IsuArenaMenu.s_AgentIds.Count();
	}

	protected int SlotColor(int slot)
	{
		if (slot >= 0 && slot < IsuArenaMenu.s_ColR.Count())
			return ARGBF(1.0, IsuArenaMenu.s_ColR[slot], IsuArenaMenu.s_ColG[slot], IsuArenaMenu.s_ColB[slot]);
		return ARGB(255, 171, 195, 200);
	}

	protected int HpColor(int hp)
	{
		if (hp > 60) return ARGB(255, 97, 228, 195);
		if (hp > 30) return ARGB(255, 255, 202, 110);
		return ARGB(255, 255, 139, 128);
	}

	protected void Collect(int nowMs)
	{
		m_Active.Clear();
		m_Actors.Clear();
		foreach (string key, IsuAgentTag t : IsuNametagStore.s_Agents)
		{
			if (IsuNametagStore.IsStale(t, nowMs) || t.name == "")
				continue;
			Object obj = GetGame().GetObjectByNetworkId(t.low, t.high);
			if (!obj && !t.hasPos)
				continue;

			// Stable arena order, no gaps for inactive slots. Even unknown
			// names get distinct rows in the order received.
			int order = SlotFor(t);
			int index = m_Active.Count();
			while (index > 0 && SlotFor(m_Active[index - 1]) > order)
				index--;
			if (index == m_Active.Count())
			{
				m_Active.Insert(t);
				m_Actors.Insert(obj);
			}
			else
			{
				m_Active.InsertAt(t, index);
				m_Actors.InsertAt(obj, index);
			}
			if (m_Active.Count() >= IsuArenaMenu.s_AgentIds.Count())
				break;
		}
	}

	protected void HideFrom(int first)
	{
		for (int i = first; i < m_Rows.Count(); i++)
		{
			Widget root = m_Rows[i].root;
			if (root && root.IsVisible())
				root.Show(false);
		}
	}

	protected void DrawRow(IsuSquadRow row, IsuAgentTag t, Object obj, Man player)
	{
		string suffix = "";
		vector apos = t.pos;
		if (obj)
			apos = obj.GetPosition();
		else
			suffix = " " + IsuUiText.Choose("(far)", "(fern)");
		row.SetName(t.name, suffix);
		row.chip.SetColor(SlotColor(SlotFor(t)));
		string distTxt = "-";
		if (player)
		{
			vector pp = player.GetPosition();
			int dist = Math.Round(vector.Distance(pp, apos));
			distTxt = dist.ToString() + " m";
			if (dist >= 10000)
			{
				int distKm = Math.Round(dist / 1000.0);
				distTxt = distKm.ToString() + " km";
			}
		}
		row.distanceLabel.SetText(distTxt);
		row.actionLabel.SetText(ActionText(t.actionId));
		int hp = Math.Clamp(t.hp, 0, 100);
		int color = HpColor(hp);
		row.hpLabel.SetText(hp.ToString() + "%");
		row.hpLabel.SetColor(color);
		row.fill.SetSize(hp / 100.0, 1);
		row.fill.SetColor(color);
		row.fill.Show(hp > 0);
		row.intentLabel.SetText(t.intent);
	}

	void Update()
	{
		int mode = IsuArenaMenu.s_SquadHudMode;
		// At small resolutions a row can cover buttons. Keep the chosen HUD
		// side and restore it automatically once our menus close.
		UIScriptedMenu current = GetGame().GetUIManager().GetMenu();
		if (IsuRadialMenu.Cast(current) || IsuArenaMenu.Cast(current))
			mode = 0;
		if (mode == 0)
		{
			if (m_LastMode != 0)
				HideFrom(0);
			m_LastMode = 0;
			return;
		}
		// Network data changes about every 3 s. Five refreshes per second
		// keep metre distances current without repainting every frame.
		int nowMs = GetGame().GetTime();
		if (mode == m_LastMode && nowMs >= m_LastUpdate && nowMs - m_LastUpdate < UPDATE_MS)
			return;
		m_LastMode = mode;
		m_LastUpdate = nowMs;
		Collect(nowMs);
		int count = m_Active.Count();
		HideFrom(count);
		if (count == 0)
			return;
		int scrW, scrH;
		GetScreenSize(scrW, scrH);
		if (scrW <= 32 || scrH <= 32)
			return;

		float total = (count - 1) * PITCH + ROW_H;
		float factor = Math.Min(1.0, Math.Min((scrW - 2 * EDGE_MARGIN) / PANEL_W, (scrH - 2 * EDGE_MARGIN) / total));
		float px = EDGE_MARGIN;
		float py = Math.Min(180.0, scrH - EDGE_MARGIN - total * factor);
		if (mode == 2)
		{
			px = scrW - PANEL_W * factor - EDGE_MARGIN;
			py = EDGE_MARGIN;
		}

		Man player = GetGame().GetPlayer();
		for (int i = 0; i < count; i++)
		{
			if (i >= m_Rows.Count())
				m_Rows.Insert(new IsuSquadRow());
			IsuSquadRow row = m_Rows[i];
			if (!row.root && !row.Create())
				continue;
			row.Fit(px, py + i * PITCH * factor, PANEL_W, ROW_H, factor);
			DrawRow(row, m_Active[i], m_Actors[i], player);
		}
	}
}
