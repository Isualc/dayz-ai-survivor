// IsuVoice - Six direct commands around a shared target, matching the arena.
// Action IDs and the targeted command payload stay unchanged. Both the wheel
// and the squad HUD measure UTF-8 labels after fitting them to the screen.

class IsuCommandText
{
	// Reserve the suffix (e.g. "(far)") even when a wide name needs truncation.
	static void Fit(TextWidget label, string value, string suffix = "")
	{
		if (!label)
			return;
		label.SetText(value + suffix);
		int width, height;
		float available, lineHeight;
		label.GetScreenSize(available, lineHeight);
		label.GetTextSize(width, height);
		if (width <= available || available <= 0)
			return;
		int low = 0;
		int high = value.LengthUtf8();
		while (low < high)
		{
			int middle = (low + high + 1) / 2;
			label.SetText(value.SubstringUtf8(0, middle) + "..." + suffix);
			label.GetTextSize(width, height);
			if (width > available)
				high = middle - 1;
			else
				low = middle;
		}
		label.SetText(value.SubstringUtf8(0, low) + "..." + suffix);
	}
}

class IsuRadialMetric
{
	Widget widget;
	float x;
	float y;
	float width;
	float height;
	int textSize;
}

class IsuRadialMenu extends UIScriptedMenu
{
	// Ziel-Snapshot, vom Oeffner (MissionGameplay) vor ShowScriptedMenu gesetzt.
	static bool s_HasTarget = false;
	static int s_TargetLow = 0;
	static int s_TargetHigh = 0;
	static string s_TargetName = "next NPC";

	// Anvisierter Bodenpunkt beim Oeffnen (fuer den "Go to"-Chip): der NPC laeuft
	// genau dorthin, wohin der Spieler zeigt (z.B. auf gefundenes Loot).
	static bool s_HasAimPos = false;
	static float s_AimX = 0.0;
	static float s_AimZ = 0.0;

	// Anvisiertes loses Item beim Oeffnen. Ist eins da, wird der "Go to"-Chip zum
	// "Hol das": der NPC laeuft hin, hebt es auf und zieht es an / schultert es.
	static bool s_HasAimItem = false;
	static string s_AimItemClass = "";

	// Button-Reihenfolge muss zum Layout (BtnAct0..BtnAct5) passen.
	static ref TStringArray s_Actions = {"follow", "halt", "comehere", "loot", "engage", "gotoaim"};
	static const float BASE_W = 840.0;
	static const float BASE_H = 500.0;

	protected ButtonWidget m_Act0;
	protected ButtonWidget m_Act1;
	protected ButtonWidget m_Act2;
	protected ButtonWidget m_Act3;
	protected ButtonWidget m_Act4;
	protected ButtonWidget m_Act5;
	protected TextWidget m_Center;
	protected TextWidget m_CenterNote;
	protected ButtonWidget m_Close;
	protected ImageWidget m_CloseBg;
	protected TextWidget m_AimKey;
	protected Widget m_Selector;
	protected ref array<ref IsuRadialMetric> m_Metrics;
	protected ref array<ImageWidget> m_ActionBgs;
	protected ref array<TextWidget> m_ActionLabels;
	protected ref array<TextWidget> m_ActionNotes;
	protected int m_LastScreenW = -1;
	protected int m_LastScreenH = -1;
	protected int m_LastLanguageRevision = -1;
	protected int m_Hovered = -1;
	protected float m_UiScale = 1.0;
	protected float m_DetailElapsed;

	override Widget Init()
	{
		if (layoutRoot)
			return layoutRoot;
		layoutRoot = GetGame().GetWorkspace().CreateWidgets("IsuVoice/GUI/isu_radial_menu.layout");
		if (!layoutRoot)
			return null;

		m_Act0 = ButtonWidget.Cast(layoutRoot.FindAnyWidget("BtnAct0"));
		m_Act1 = ButtonWidget.Cast(layoutRoot.FindAnyWidget("BtnAct1"));
		m_Act2 = ButtonWidget.Cast(layoutRoot.FindAnyWidget("BtnAct2"));
		m_Act3 = ButtonWidget.Cast(layoutRoot.FindAnyWidget("BtnAct3"));
		m_Act4 = ButtonWidget.Cast(layoutRoot.FindAnyWidget("BtnAct4"));
		m_Act5 = ButtonWidget.Cast(layoutRoot.FindAnyWidget("BtnAct5"));
		m_Center = TextWidget.Cast(layoutRoot.FindAnyWidget("RadialCenter"));
		m_CenterNote = TextWidget.Cast(layoutRoot.FindAnyWidget("RadialTargetDetail"));
		m_Close = ButtonWidget.Cast(layoutRoot.FindAnyWidget("BtnRadialClose"));
		m_CloseBg = ImageWidget.Cast(layoutRoot.FindAnyWidget("RadialCloseBg"));
		m_AimKey = TextWidget.Cast(layoutRoot.FindAnyWidget("KeyText5"));
		m_Selector = layoutRoot.FindAnyWidget("Selector");
		m_ActionBgs = new array<ImageWidget>();
		m_ActionLabels = new array<TextWidget>();
		m_ActionNotes = new array<TextWidget>();
		for (int idx = 0; idx < 6; idx++)
		{
			m_ActionBgs.Insert(ImageWidget.Cast(layoutRoot.FindAnyWidget("ActBg" + idx.ToString())));
			m_ActionLabels.Insert(TextWidget.Cast(layoutRoot.FindAnyWidget("ActLabel" + idx.ToString())));
			m_ActionNotes.Insert(TextWidget.Cast(layoutRoot.FindAnyWidget("ActNote" + idx.ToString())));
		}
		m_Metrics = new array<ref IsuRadialMetric>();
		float createdRootW, createdRootH;
		layoutRoot.GetSize(createdRootW, createdRootH);
		float designFactor = 1.0;
		if (createdRootW > 0)
			designFactor = BASE_W / createdRootW;
		CaptureMetrics(layoutRoot, 0, 0, designFactor);
		FitToScreen();

		return layoutRoot;
	}

	// Every widget in this layout uses exact, left/top-relative coordinates.
	// CreateWidgets can already multiply GetPos/GetSize by the engine UI scale.
	// Remove that measured factor from every local rectangle before adding its
	// already-normalized parent offset. Font userIDs remain authored point sizes.
	protected void CaptureMetrics(Widget w, float parentX, float parentY, float designFactor)
	{
		if (!w)
			return;
		IsuRadialMetric metric = new IsuRadialMetric();
		metric.widget = w;
		w.GetPos(metric.x, metric.y);
		metric.x = metric.x * designFactor + parentX;
		metric.y = metric.y * designFactor + parentY;
		if (w == layoutRoot)
		{
			metric.x = 0;
			metric.y = 0;
		}
		w.GetSize(metric.width, metric.height);
		metric.width = metric.width * designFactor;
		metric.height = metric.height * designFactor;
		metric.textSize = w.GetUserID();
		m_Metrics.Insert(metric);
		Widget child = w.GetChildren();
		while (child)
		{
			CaptureMetrics(child, metric.x, metric.y, designFactor);
			child = child.GetSibling();
		}
	}

	protected void FitToScreen()
	{
		if (!layoutRoot || !m_Metrics)
			return;
		int screenW, screenH;
		GetScreenSize(screenW, screenH);
		if (screenW <= 32 || screenH <= 32)
			return;
		if (screenW == m_LastScreenW && screenH == m_LastScreenH)
			return;
		m_LastScreenW = screenW;
		m_LastScreenH = screenH;
		m_UiScale = Math.Min(1.0, Math.Min((screenW - 32) / BASE_W, (screenH - 32) / BASE_H));
		float originX = (screenW - BASE_W * m_UiScale) * 0.5;
		float originY = (screenH - BASE_H * m_UiScale) * 0.5;
		for (int idx = 0; idx < m_Metrics.Count(); idx++)
		{
			IsuRadialMetric metric = m_Metrics[idx];
			metric.widget.SetScreenSize(metric.width * m_UiScale, metric.height * m_UiScale);
			metric.widget.SetScreenPos(originX + metric.x * m_UiScale, originY + metric.y * m_UiScale);
			TextWidget text = TextWidget.Cast(metric.widget);
			if (text && metric.textSize > 0)
				text.SetTextExactSize(Math.Round(metric.textSize * m_UiScale));
		}
		if (m_Close)
		{
			m_Close.SetTextProportion(0.44);
			m_Close.SetTextColor(m_Close.GetColor());
		}
		RefreshLabels();
		HighlightSlice(m_Hovered);
	}

	protected void SetLabel(string name, string english, string german)
	{
		TextWidget label = TextWidget.Cast(layoutRoot.FindAnyWidget(name));
		if (label)
			label.SetText(IsuUiText.Choose(english, german));
	}

	protected string ActionLabel(int idx)
	{
		if (idx == 0) return IsuUiText.Choose("Follow me", "Mir folgen");
		if (idx == 1) return IsuUiText.Choose("Hold position", "Position halten");
		if (idx == 2) return IsuUiText.Choose("Regroup", "Zu mir");
		if (idx == 3) return IsuUiText.Choose("Find supplies", "Vorräte suchen");
		if (idx == 4) return IsuUiText.Choose("Engage", "Angreifen");
		if (s_HasAimItem) return IsuUiText.Choose("Pick up item", "Aufheben");
		return IsuUiText.Choose("Go there", "Dorthin gehen");
	}

	protected string ActionNote(int idx)
	{
		if (idx == 0) return IsuUiText.Choose("Stay close to me", "In meiner Nähe bleiben");
		if (idx == 1) return IsuUiText.Choose("Stop and wait", "Anhalten und warten");
		if (idx == 2) return IsuUiText.Choose("Move to my position", "Zu meiner Position laufen");
		if (idx == 3) return IsuUiText.Choose("Search the area", "Umgebung durchsuchen");
		if (idx == 4) return IsuUiText.Choose("Face nearby threats", "Gegner in der Nähe");
		if (s_HasAimItem) return IsuUiText.Choose("Collect marked item", "Markiertes Objekt holen");
		return IsuUiText.Choose("Move to marked point", "Zum markierten Punkt");
	}

	protected bool HasDestination()
	{
		return s_HasAimItem || s_HasAimPos;
	}

	// The nearest recipient is resolved server-side at send time. Never guess a
	// name for that mode. The aimed point and item are fixed when the menu opens.
	protected string TargetDetail()
	{
		if (s_HasAimItem)
			return IsuUiText.Choose("Item: ", "Objekt: ") + s_AimItemClass;
		if (s_HasTarget)
		{
			string key = s_TargetLow.ToString() + "_" + s_TargetHigh.ToString();
			IsuAgentTag tag;
			if (IsuNametagStore.s_Agents.Find(key, tag) && !IsuNametagStore.IsStale(tag, GetGame().GetTime()) && tag.name != "")
				return tag.hp.ToString() + "% HP   /   " + IsuSquadHud.ActionText(tag.actionId);
			return IsuUiText.Choose("Direct command", "Direkter Befehl");
		}
		if (s_HasAimPos && GetGame().GetPlayer())
		{
			vector pos = GetGame().GetPlayer().GetPosition();
			int distance = Math.Round(vector.Distance(pos, Vector(s_AimX, pos[1], s_AimZ)));
			return IsuUiText.Choose("Marked point: ", "Zielpunkt: ") + distance.ToString() + " m";
		}
		return IsuUiText.Choose("Selected when you send", "Auswahl beim Senden");
	}

	protected void RefreshLabels()
	{
		if (!layoutRoot)
			return;
		m_LastLanguageRevision = IsuUiText.s_Revision;
		SetLabel("RadialTitle", "SURVIVOR / COMMANDS", "SURVIVOR / BEFEHLE");
		SetLabel("RadialTargetLabel", "RECIPIENT", "EMPFÄNGER");
		SetLabel("RadialHint", "Left-click or press 1-6 to send immediately.", "Linksklick oder Taste 1-6 sendet den Befehl sofort.");
		SetLabel("RadialCancel", "ESC   Cancel", "ESC   Abbrechen");
		for (int idx = 0; idx < 6; idx++)
		{
			if (m_ActionLabels[idx])
				m_ActionLabels[idx].SetText(ActionLabel(idx));
			if (m_ActionNotes[idx])
				m_ActionNotes[idx].SetText(ActionNote(idx));
		}
		if (!HasDestination())
		{
			SetLabel("ActNote5", "Aim at a point first", "Erst Ziel anvisieren");
			if (m_AimKey)
			{
				m_AimKey.SetText("-");
				m_AimKey.SetColor(ARGB(255, 255, 202, 110));
			}
		}
		else if (m_AimKey)
		{
			m_AimKey.SetText("6");
			m_AimKey.SetColor(ARGB(255, 97, 228, 195));
		}
		if (m_Act5)
			m_Act5.Enable(HasDestination());
		string recipient = IsuUiText.Choose("Nearest survivor", "Nächster Überlebender");
		if (s_HasTarget)
			recipient = s_TargetName;
		IsuCommandText.Fit(m_Center, recipient);
		IsuCommandText.Fit(m_CenterNote, TargetDetail());
	}

	override void Update(float timeslice)
	{
		super.Update(timeslice);
		FitToScreen();
		if (m_LastLanguageRevision != IsuUiText.s_Revision)
			RefreshLabels();
		m_DetailElapsed += timeslice;
		if (m_DetailElapsed >= 0.5 && !s_HasAimItem)
		{
			m_DetailElapsed = 0;
			IsuCommandText.Fit(m_CenterNote, TargetDetail());
		}
	}

	override bool UseMouse()
	{
		return true;
	}

	override bool UseKeyboard()
	{
		return true;
	}

	override void OnShow()
	{
		super.OnShow();
		RefreshLabels();
		FitToScreen();
		HighlightSlice(-1);
		SetFocus(layoutRoot);
		GetGame().GetInput().ChangeGameFocus(1);
		GetGame().GetUIManager().ShowUICursor(true);
		GetGame().GetMission().PlayerControlDisable(INPUT_EXCLUDE_ALL);
	}

	override void OnHide()
	{
		GetGame().GetInput().ChangeGameFocus(-1);
		GetGame().GetUIManager().ShowUICursor(false);
		GetGame().GetMission().PlayerControlEnable(true);
		super.OnHide();
	}

	protected ButtonWidget ActButton(int idx)
	{
		if (idx == 0) return m_Act0;
		if (idx == 1) return m_Act1;
		if (idx == 2) return m_Act2;
		if (idx == 3) return m_Act3;
		if (idx == 4) return m_Act4;
		return m_Act5;
	}

	// Preserve the warning palette even on hover. The accent stripe also marks
	// selection without relying on colour. Index 6 is the close button.
	protected void HighlightSlice(int idx)
	{
		if (idx == 5 && !HasDestination())
			idx = -1;
		m_Hovered = idx;
		if (!m_ActionBgs)
			return;
		if (m_CloseBg)
		{
			int closeColor = ARGB(255, 37, 52, 57);
			if (idx == 6)
				closeColor = ARGB(255, 21, 86, 79);
			m_CloseBg.SetColor(closeColor);
		}
		for (int i = 0; i < 6; i++)
		{
			int bg = ARGB(255, 37, 52, 57);
			int label = ARGB(255, 236, 246, 245);
			int note = ARGB(255, 171, 195, 200);
			if (i == 4)
			{
				bg = ARGB(255, 52, 30, 33);
				label = ARGB(255, 255, 158, 145);
			}
			if (i == idx)
			{
				bg = ARGB(255, 21, 86, 79);
				if (i == 4)
					bg = ARGB(255, 114, 44, 44);
				label = ARGB(255, 255, 255, 255);
				note = ARGB(255, 222, 239, 240);
			}
			if (i == 5 && !HasDestination())
			{
				bg = ARGB(255, 24, 33, 38);
				label = ARGB(255, 149, 166, 173);
				note = ARGB(255, 255, 202, 110);
			}
			if (m_ActionBgs[i]) m_ActionBgs[i].SetColor(bg);
			if (m_ActionLabels[i]) m_ActionLabels[i].SetColor(label);
			if (m_ActionNotes[i]) m_ActionNotes[i].SetColor(note);
		}
		if (m_Selector)
		{
			m_Selector.Show(idx >= 0 && idx < 6);
			if (idx >= 0 && idx < 6)
			{
				int accent = ARGB(255, 97, 228, 195);
				if (idx == 4)
					accent = ARGB(255, 255, 158, 145);
				m_Selector.SetColor(accent);
				float x, y, width, height;
				ActButton(idx).GetScreenPos(x, y);
				ActButton(idx).GetScreenSize(width, height);
				m_Selector.SetScreenPos(x, y);
				m_Selector.SetScreenSize(3 * m_UiScale, height);
			}
		}
	}

	override bool OnMouseEnter(Widget w, int x, int y)
	{
		if (w == m_Close)
		{
			HighlightSlice(6);
			return true;
		}
		for (int idx = 0; idx < 6; idx++)
		{
			if (w == ActButton(idx))
			{
				HighlightSlice(idx);
				return true;
			}
		}
		return super.OnMouseEnter(w, x, y);
	}

	override bool OnMouseLeave(Widget w, Widget enterW, int x, int y)
	{
		if (w == m_Close || (m_Hovered >= 0 && m_Hovered < 6 && w == ActButton(m_Hovered)))
			HighlightSlice(-1);
		return super.OnMouseLeave(w, enterW, x, y);
	}

	protected void DoAction(int idx)
	{
		if (idx < 0 || idx >= s_Actions.Count() || GetGame().GetUIManager().GetMenu() != this)
			return;
		string action = s_Actions[idx];
		string extra = "";

		PlayerBase pb = PlayerBase.Cast(GetGame().GetPlayer());
		if (!pb || (action == "gotoaim" && !HasDestination()))
			return;

		if (action == "follow")
		{
			// Spielername als Folgeziel; '|' rausfiltern (Trennzeichen im Protokoll)
			string n = "";
			if (pb.GetIdentity())
				n = pb.GetIdentity().GetName();
			n.Replace("|", "");
			// Immer ein Feld senden (Stern = kein Namensfilter -> naechster
			// Spieler), damit die follow-Zeile nie zu kurz wird.
			if (n == "")
				n = "*";
			extra = n;
		}
		else if (action == "comehere")
		{
			// "Komm zu mir" = goto auf die Spielerposition (nutzt den goto-Pfad)
			action = "goto";
			vector pp = pb.GetPosition();
			extra = pp[0].ToString() + "|" + pp[2].ToString();
		}
		else if (action == "gotoaim")
		{
			if (s_HasAimItem)
			{
				// Auf ein Item gezeigt -> "Hol das": hingehen, aufheben, anziehen.
				action = "fetch";
				extra = s_AimItemClass;
			}
			else
			{
				// Auf den Boden gezeigt -> "Go to": zum anvisierten Punkt laufen.
				action = "goto";
				extra = s_AimX.ToString() + "|" + s_AimZ.ToString();
			}
		}

		IsuNpcCommand.SendTargeted(action, s_HasTarget, s_TargetLow, s_TargetHigh, extra);
		GetGame().GetUIManager().HideScriptedMenu(this);
	}

	// Top-row digits are contiguous in KeyCode. Leave the configured numpad
	// shortcuts alone. This handler belongs only to the active wheel.
	override bool OnKeyDown(Widget w, int x, int y, int key)
	{
		if (key == KeyCode.KC_ESCAPE)
		{
			GetGame().GetUIManager().HideScriptedMenu(this);
			return true;
		}
		if (key >= KeyCode.KC_1 && key <= KeyCode.KC_6)
		{
			DoAction(key - KeyCode.KC_1);
			return true;
		}
		return super.OnKeyDown(w, x, y, key);
	}

	override bool OnClick(Widget w, int x, int y, int button)
	{
		if (button != MouseState.LEFT)
			return false;
		if (w == m_Close)
		{
			GetGame().GetUIManager().HideScriptedMenu(this);
			return true;
		}
		for (int idx = 0; idx < 6; idx++)
		{
			if (w == ActButton(idx))
			{
				DoAction(idx);
				return true;
			}
		}
		return super.OnClick(w, x, y, button);
	}
}
