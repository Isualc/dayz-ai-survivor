// Expansion's ModifierBase.Tick skips Hunger, Thirst and HeatComfort on AI.
// The bridge updates its own registered NPC only. DayZ still digests portions.
class IsuMetabolism
{
	private ref HumanMovementState m_Movement = new HumanMovementState();
	private float m_LastTick;

	void Reset()
	{
		m_LastTick = 0;
	}

	void StartFresh(eAIBase npc)
	{
		Reset();
		if (!IsuAgentRegistry.IsAgent(npc) || IsuAgentRegistry.IsBrMode(npc))
			return;

		npc.GetStatWater().Set(2600);
		npc.GetStatEnergy().Set(2900);
	}

	void Update(eAIBase npc)
	{
		float now = GetGame().GetTickTime();
		float dt = Math.Clamp(now - m_LastTick, 0, 3);
		if (m_LastTick == 0)
			dt = 0;
		m_LastTick = now;
		if (dt <= 0 || !npc || !npc.IsAlive() || !IsuAgentRegistry.IsAgent(npc) || IsuAgentRegistry.IsBrMode(npc))
			return;

		ModifiersManager manager = npc.GetModifiersManager();
		if (!manager || !npc.GetStomach())
			return;

		npc.GetMovementState(m_Movement);
		float heat = npc.GetStatHeatComfort().Get();
		float water = npc.GetStatWater().Get();
		float energy = npc.GetStatEnergy().Get();
		int digest = npc.GetStomach().GetDigestingType();
		float loss = 0;
		float hot = 0;
		float cold = 0;
		if (!manager.IsModifierActive(eModifiers.MDF_TEMPERATURE))
		{
			hot = Math.Clamp(Math.InverseLerp(PlayerConstants.WATER_LOSS_THRESHOLD_HC_PLUS_LOW, PlayerConstants.WATER_LOSS_THRESHOLD_HC_PLUS_HIGH, heat), 0, 1);
			cold = Math.Clamp(Math.InverseLerp(PlayerConstants.ENERGY_LOSS_THRESHOLD_HC_MINUS_LOW, PlayerConstants.ENERGY_LOSS_THRESHOLD_HC_MINUS_HIGH, heat), 0, 1);
		}

		// If another mod activates a vanilla modifier, let it own that stat.
		if (!manager.IsModifierActive(eModifiers.MDF_THIRST))
		{
			float waterRate = MiscGameplayFunctions.GetWaterMetabolicSpeed(m_Movement.m_iMovement);
			waterRate *= PlayerConstants.CONSUMPTION_MULTIPLIER_BASE + water / PlayerConstants.SL_WATER_MAX;
			npc.GetStatWater().Add(-dt * (waterRate + hot * PlayerConstants.WATER_LOSS_HC_PLUS_HIGH));
			if (water <= PlayerConstants.LOW_WATER_THRESHOLD && (digest & PlayerStomach.DIGESTING_WATER) == 0)
				loss += PlayerConstants.LOW_WATER_DAMAGE_PER_SEC;
		}
		if (!manager.IsModifierActive(eModifiers.MDF_HUNGER))
		{
			float energyRate = MiscGameplayFunctions.GetEnergyMetabolicSpeed(m_Movement.m_iMovement);
			energyRate *= PlayerConstants.CONSUMPTION_MULTIPLIER_BASE + energy / PlayerConstants.SL_ENERGY_MAX;
			npc.GetStatEnergy().Add(-dt * (energyRate + cold * PlayerConstants.ENERGY_LOSS_HC_MINUS_HIGH));
			if (energy <= PlayerConstants.LOW_ENERGY_THRESHOLD && (digest & PlayerStomach.DIGESTING_ENERGY) == 0)
				loss += PlayerConstants.LOW_ENERGY_DAMAGE_PER_SEC;
		}
		if (loss > 0)
			npc.AddHealth("GlobalHealth", "Health", -dt * loss);
	}
}
