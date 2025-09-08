# env/agents.py

from mesa import Agent

class BaseAgent(Agent):
    def __init__(self, unique_id, model, pos=None):
        super().__init__(unique_id, model)
        self.pos = pos
        self.command = None

    def set_command(self, cmd):
        """
        Sets the command for the agent for the current tick.
        The command should come directly from the LLM planner.
        """
        self.command = cmd

    def step(self):
        """
        Executes the command received from the LLM planner.
        No decision logic here; simply attempts to execute the commanded action.
        """
        if not self.command:
            return

        command_type = self.command.get("type")
        
        if command_type == "move":
            to = tuple(self.command.get("to", self.pos))
            if self.model.grid.out_of_bounds(to) is False:
                # Pre-condition check: Can this agent move through rubble?
                # Only trucks can move through rubble (or clear it).
                if not isinstance(self, TruckAgent):
                    agents_at_target = self.model.grid.get_cell_list_contents(to)
                    if any(isinstance(a, RubbleAgent) for a in agents_at_target):
                        # Agent cannot move through rubble, command failed to execute.
                        # The LLM needs to learn this through observations.
                        return 
                
                # Execute move
                self.model.grid.move_agent(self, to)
                self.pos = to  # Update agent's internal pos after moving
                
                # Battery drain for drones after movement
                if isinstance(self, DroneAgent):
                    if self.battery > 0:
                        self.battery = max(0, self.battery - 1)
                    else:
                        # Drone out of battery, cannot move.
                        # LLM should observe this and command recharge.
                        pass 
                        
        elif command_type == "act":
            self._do_act(self.command)

    def advance(self):
        # with SimultaneousActivation, we separate state commit here if needed
        pass

    def _do_act(self, cmd):
        """
        Placeholder for agent-specific actions.
        Subclasses implement their specific actions.
        """
        pass

class Survivor(BaseAgent):
    def __init__(self, unique_id, model, pos=None, health=100, life_deadline=200):
        super().__init__(unique_id, model, pos)
        self.health = health
        self.life_deadline = life_deadline
        self._picked = False  # Flagged by MedicAgent when picked up
        self._dead = False    # Set when health/deadline expires

    def step(self):
        """
        Survivors passively lose health and approach their deadline.
        No LLM commands directly control survivors.
        """
        if not self._picked and not self._dead:
            self.life_deadline -= 1
            self.health = max(0, self.health - 0.5) # Health deteriorates over time
            if self.life_deadline <= 0 or self.health <= 0:
                self._dead = True

    def advance(self):
        pass

class MedicAgent(BaseAgent):
    kind = "medic"
    def __init__(self, unique_id, model, pos=None, speed_normal=1.0, speed_carrying=0.5):
        super().__init__(unique_id, model, pos)
        self.carrying = False
        self.carrying_id = None # Unique ID of the survivor being carried
        self.speed_normal = speed_normal
        self.speed_carrying = speed_carrying

    def step(self):
        """
        Medics execute commands, and have a slowdown when carrying.
        The slowdown is a *mechanism* of the agent, not a *decision*.
        """
        if self.carrying:
            # Implement slowdown: skip movement every other tick if carrying
            if hasattr(self.model, 'schedule') and self.model.schedule.steps % 2 == 1:
                # If command is 'move' and we're slowing down, don't call super().step()
                if self.command and self.command.get("type") == "move":
                    return 
        super().step() # Execute BaseAgent's step, which handles the actual command

    def _do_act(self, cmd):
        """
        Executes 'pickup_survivor' or 'drop_at_hospital' if conditions allow.
        """
        action = cmd.get("action_name")
        
        if action == "pickup_survivor":
            # Pre-condition check for pickup:
            # - Not already carrying
            # - Survivor exists at current position, is not picked, and not dead
            if not self.carrying:
                cell_agents = self.model.grid.get_cell_list_contents([self.pos])
                surv = next((a for a in cell_agents if isinstance(a, Survivor) and not a._picked and not a._dead), None)
                if surv:
                    # Execute pickup
                    self.carrying = True
                    self.carrying_id = surv.unique_id
                    surv._picked = True  # Flag survivor as picked, model.step() will remove it

        elif action == "drop_at_hospital":
            # Pre-condition check for drop:
            # - Carrying a survivor
            # - At a hospital location
            if self.carrying:
                hospital_at_pos = any(isinstance(a, HospitalAgent) for a in self.model.grid.get_cell_list_contents([self.pos]))
                if hospital_at_pos:
                    # Execute drop
                    self.model.add_to_hospital_queue(self.pos, str(self.carrying_id))
                    self.carrying = False
                    self.carrying_id = None

class TruckAgent(BaseAgent):
    kind = "truck"
    def __init__(self, unique_id, model, pos=None, mode="water", water_max=30, tools_max=10):
        super().__init__(unique_id, model, pos)
        self.mode = mode # e.g., "water" for fires, could expand for "rubble"
        self.water_max = water_max
        self.tools_max = tools_max
        self.water = water_max
        self.tools = tools_max

    def _do_act(self, cmd):
        """
        Executes 'extinguish_fire', 'clear_rubble', or 'resupply' if conditions allow.
        """
        action = cmd.get("action_name")
        
        if action == "extinguish_fire":
            # Pre-condition check:
            # - Has water
            # - FireAgent at current position
            if self.water > 0:
                cell_agents = self.model.grid.get_cell_list_contents([self.pos])
                fire_agent = next((a for a in cell_agents if isinstance(a, FireAgent)), None)
                if fire_agent:
                    # Execute extinguish
                    fire_agent.extinguished = True
                    self.water -= 1
                    self.model.fires_extinguished += 1 # Update model metric

        elif action == "clear_rubble":
            # Pre-condition check:
            # - Has tools
            # - RubbleAgent at current position
            if self.tools > 0:
                cell_agents = self.model.grid.get_cell_list_contents([self.pos])
                rubble_agent = next((a for a in cell_agents if isinstance(a, RubbleAgent)), None)
                if rubble_agent:
                    # Execute clear rubble
                    rubble_agent.cleared = True
                    self.tools -= 1
                    self.model.roads_cleared += 1 # Update model metric

        elif action == "resupply":
            # Pre-condition check:
            # - At a DepotAgent location
            depot_at_pos = any(isinstance(a, DepotAgent) for a in self.model.grid.get_cell_list_contents([self.pos]))
            if depot_at_pos:
                # Execute resupply
                self.water = self.water_max
                self.tools = self.tools_max
                # Model doesn't track truck resupplies directly; only drone battery recharges.
                # You could add self.model.truck_resupplies += 1 if desired.

class DroneAgent(BaseAgent):
    kind = "drone"
    def __init__(self, unique_id, model, pos=None, battery_max=80):
        super().__init__(unique_id, model, pos)
        self.battery_max = battery_max
        self.battery = battery_max
        self.kind="Drone" # Ensure this matches agent_portrayal

    def step(self):
        """
        Drone only moves if it has battery. Battery drain is handled in BaseAgent.step()
        for movement. No recharge logic here.
        """
        # If battery is 0, BaseAgent.step() (which handles movement) will not allow it to move if commanded.
        # Battery drain on movement is handled in BaseAgent.step().
        # Recharge is an 'act' commanded by the LLM.
        super().step() 

    def _do_act(self, cmd):
        """
        Executes 'recharge' if at a depot.
        """
        action = cmd.get("action_name")
        if action == "recharge":
            # Pre-condition check:
            # - At a DepotAgent location
            cell_agents = self.model.grid.get_cell_list_contents([self.pos])
            depot_at_pos = any(isinstance(a, DepotAgent) for a in cell_agents)
            if depot_at_pos:
                # Execute recharge
                self.battery = self.battery_max
                self.model.battery_recharges += 1 # Update model metric
        elif action == "explore":
            # This is a conceptual action; actual exploration is via 'move' commands.
            # No specific 'act' beyond movement is usually needed for exploration.
            pass

# Static Infrastructure Agents (no changes needed for decision logic)
class HospitalAgent(BaseAgent):
    def __init__(self, unique_id, model, pos, capacity=5):
        super().__init__(unique_id, model, pos)
        self.kind = "hospital"
        self.capacity = capacity
        self.processing_time = 3
        self.current_patient_id = None
        self.processing_remaining = 0

    def step(self):
        pass # HospitalAgent's main logic is in CrisisModel._process_hospital_queues

    def advance(self):
        pass

class FireAgent(BaseAgent):
    def __init__(self, unique_id, model, pos, intensity=50):
        super().__init__(unique_id, model, pos)
        self.kind = "fire"
        self.intensity = intensity
        self.extinguished = False

    def step(self):
        # Fire spread is a passive environmental dynamic, not an LLM decision.
        # It's better placed in dynamics.py or the model's step,
        # but if kept here, it's still an environmental process.
        # No LLM control here.
        # (Consider moving this to dynamics.py for cleaner separation as per project structure)
        if not self.extinguished and self.model.random.random() < self.model.p_fire_spread: # Using model's param
            neighbors = self.model.grid.get_neighborhood(self.pos, moore=True, include_center=False)
            for pos in neighbors:
                agents_at_pos = self.model.grid.get_cell_list_contents(pos)
                if not any(isinstance(a, FireAgent) for a in agents_at_pos) and \
                   self.model.cell_type(pos[0], pos[1]) in ("road", "building", "empty"):
                    if self.model.random.random() < 0.3: # Chance to successfully create new fire
                        fire_id = self.model.next_id()
                        new_fire = FireAgent(fire_id, self.model, pos=pos, intensity=30)
                        self.model.grid.place_agent(new_fire, pos)
                        self.model.schedule.add(new_fire)
                        break

    def advance(self):
        pass

class RubbleAgent(BaseAgent):
    def __init__(self, unique_id, model, pos):
        super().__init__(unique_id, model, pos)
        self.kind = "rubble"
        self.cleared = False

    def step(self):
        pass

    def advance(self):
        pass

class DepotAgent(BaseAgent):
    def __init__(self, unique_id, model, pos):
        super().__init__(unique_id, model, pos)
        self.kind = "depot"

    def step(self):
        pass

    def advance(self):
        pass

# Keep the original class names for backward compatibility if needed elsewhere
Hospital = HospitalAgent
Fire = FireAgent
Rubble = RubbleAgent
Depot = DepotAgent