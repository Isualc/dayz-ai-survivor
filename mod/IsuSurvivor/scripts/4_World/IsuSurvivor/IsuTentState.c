// Read the authoritative TentBase opening mask. The animation phases are
// refreshed asynchronously and IsManipulatedEntrance() tracks interaction.
modded class TentBase
{
	string IsuTentState()
	{
		if (IsHologram() || IsBeingPlaced())
			return "unknown";

		// In vanilla a set bit means closed. LargeTent's other bits are
		// windows, while PartyTent has six independently usable entrances.
		int entranceMask = 0;
		if (PartyTent.Cast(this))
			entranceMask = OPENING_0 | OPENING_1 | OPENING_2 | OPENING_3 | OPENING_4 | OPENING_5;
		else if (MediumTent.Cast(this) || LargeTent.Cast(this) || CarTent.Cast(this))
			entranceMask = OPENING_0;
		else if (!ShelterBase.Cast(this))
			return "unknown";

		if (GetState() == PACKED)
			return "packed";
		if (GetState() != PITCHED || GetHierarchyParent() || IsRuined())
			return "unknown";
		if (ShelterBase.Cast(this))
			return "shelter";
		if ((m_OpeningMask & entranceMask) == entranceMask)
			return "closed";
		return "open";
	}
}
