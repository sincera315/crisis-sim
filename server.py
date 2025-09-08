# server.py — Mesa 1.2.1 compatible, robust config handling

import os
import yaml
import socket
from typing import Dict, Tuple, Iterable, Any, List
from mesa.visualization.modules import CanvasGrid, ChartModule, TextElement
from mesa.visualization.ModularVisualization import ModularServer
from mesa.visualization.UserParam import UserSettableParameter
from env.world import CrisisModel
from env.agents import DroneAgent, MedicAgent, TruckAgent, Survivor,HospitalAgent,FireAgent,RubbleAgent,DepotAgent
MAP_PATH = "configs/map_small.yaml"
SEED = 42
CANVAS_W = 1000
CANVAS_H = 1000


# ---------------- Port utilities ----------------

def is_port_available(port: int) -> bool:
    """Check if a port is available for use."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(('127.0.0.1', port))
            return True
    except OSError:
        return False


def find_available_port(start_port: int = 8521, max_attempts: int = 100) -> int:
    """Find an available port starting from start_port."""
    for port in range(start_port, start_port + max_attempts):
        if is_port_available(port):
            return port
    raise RuntimeError(f"Could not find an available port in range {start_port}-{start_port + max_attempts}")


# ---------------- Portrayal ----------------

def agent_portrayal(agent):
    if agent is None:
        return
    agent_type = agent.__class__.__name__
    portrayal = {}

    # Mobile Agents
    if isinstance(agent, DroneAgent):
        # Cyan triangle pointing up
        portrayal = {
            "Shape": "circle",
            "r": 0.8,
            "Color": "#00bcd4",  # Cyan
            "Filled": "true",
            "text": "🚁",
            "text_color": "white",
            "Layer": 3
        }
        # Add battery indicator if available
        if hasattr(agent, 'battery'):
            battery_pct = getattr(agent, 'battery', 100) / 100.0
            if battery_pct < 0.3:
                portrayal["Color"] = "#ff5722"  # Red for low battery
            elif battery_pct < 0.6:
                portrayal["Color"] = "#ff9800"  # Orange for medium battery

    elif isinstance(agent, MedicAgent):
        # Green circle, darker when carrying survivor
        carrying = getattr(agent, "carrying", False)
        portrayal = {
            "Shape": "circle",
            "r": 0.8,
            "text": "🚑",
            "text_color": "white",
            "Color": "#1e8449" if carrying else "#2ecc71",  # Dark green if carrying
            "Filled": "true",
            "Layer": 3
        }

    elif isinstance(agent, TruckAgent):
        # Blue rectangle
        portrayal = {
            "Shape": "rect",
            "w": 0.9,
            "h": 0.9,
            "text": "🛻",
            "text_color": "white",
            "Color": "#3498db",  # Blue
            "Filled": "true",
            "Layer": 3
        }

    elif isinstance(agent, Survivor):
        # Yellow circle, red if injured/dying
        health = getattr(agent, 'health', 100)
        is_picked = getattr(agent, '_picked', False)
        is_dead = getattr(agent, '_dead', False)
        
        if is_dead:
            emoji = "💀"
            color = "#8b0000"  # Dark red for dead
        elif health < 30:
            emoji = "🚩"
            color = "#dc3545"  # Red for critical
        elif is_picked:
            emoji = "🩹"
            color = "#fd7e14"  # Orange when being carried
        else:
            emoji = "🤕"
            color = "#ffc107"  # Yellow for normal
            
        portrayal = {
            "Shape": "circle",
            "r": 0.6,
            "text": emoji,
            "text_color": "black",
            "Color": color,
            "Filled": "true",
            "Layer": 2
        }

    # Static Infrastructure
    elif agent_type in ["Hospital", "HospitalAgent"]:
        # Red cross
        portrayal = {
            "Shape": "rect",
            "w": 0.9,
            "h": 0.9,
            "Color": "#e74c3c",  # Red
            "Filled": "true",
            "Layer": 1,
            "text": "➕",
            "text_color": "white"
        }

    elif agent_type in ["Fire", "FireAgent"]:
        # Orange/red flame-like circle
        intensity = getattr(agent, 'intensity', 50)
        if intensity > 70:
            color = "#ff0000"  # Bright red for intense fire
        elif intensity > 40:
            color = "#ff4500"  # Orange-red
        else:
            color = "#ff8c00"  # Orange
            
        size = min(0.9, 0.4 + intensity/200.0)  # Size varies with intensity
        portrayal = {
            "Shape": "circle",
            "r": size,
            "Color": color,
            "text": "🔥",
            "text_color": "white",
            "Filled": "true",
            "Layer": 1
        }

    elif agent_type in ["Rubble", "RubbleAgent"]:
        # Brown/gray square for debris
        portrayal = {
            "Shape": "rect",
            "w": 0.7,
            "h": 0.7,
            "Color": "#8d6e63",
            "text": "🪨",
            "text_color": "white",
            "Filled": "true",
            "Layer": 1
        }

    elif agent_type in ["Depot", "DepotAgent"]:
        # Green diamond/square for supply depot
        portrayal = {
            "Shape": "rect",
            "w": 0.9,
            "h": 0.9,
            "Color": "#4caf50",
            "text": "📦",
            "text_color": "white",
            "Filled": "true",
            "Layer": 1
        }

    # Fallback for unknown agents
    else:
        portrayal = {
            "Shape": "circle",
            "r": 0.5,
            "Color": "#95a5a6",  # Gray
            "text": "?",
            "text_color": "white",
            "Filled": "true",
            "Layer": 1
        }

    return portrayal


# ---------------- Config helpers ----------------

def load_cfg(path: str) -> Dict:
    if not os.path.exists(path):
        # No YAML — run with an empty config
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _iter_points_from_cfg(cfg: Dict) -> Iterable[Tuple[int, int]]:
    """Yield all (x,y) points referenced in the cfg to infer bounds."""
    depot = cfg.get("depot")
    if isinstance(depot, (list, tuple)) and len(depot) == 2:
        yield (int(depot[0]), int(depot[1]))

    for key in ("hospitals", "rubble", "initial_fires", "buildings"):
        for item in cfg.get(key, []) or []:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                yield (int(item[0]), int(item[1]))

    for s in (cfg.get("survivors_list") or []):
        if isinstance(s, dict) and "pos" in s and isinstance(s["pos"], (list, tuple)) and len(s["pos"]) == 2:
            yield (int(s["pos"][0]), int(s["pos"][1]))
        elif isinstance(s, (list, tuple)) and len(s) == 2:
            yield (int(s[0]), int(s[1]))


def infer_grid_size(cfg: Dict, default: Tuple[int, int] = (20, 20)) -> Tuple[int, int]:
    """Determine (width, height) from cfg, supporting multiple schema variants."""
    grid = cfg.get("grid") or {}
    if isinstance(grid, dict) and "w" in grid and "h" in grid:
        return int(grid["w"]), int(grid["h"])

    if "width" in cfg and "height" in cfg:
        return int(cfg["width"]), int(cfg["height"])

    max_x = max_y = -1
    for (x, y) in _iter_points_from_cfg(cfg):
        if x > max_x: max_x = x
        if y > max_y: max_y = y
    if max_x >= 0 and max_y >= 0:
        return max_x + 1, max_y + 1

    return default


# ---------------- UI panels ----------------

class CrisisStatsElement(TextElement):

    def __init__(self):
        super().__init__()

    def render(self, model):
        # Get survivor statistics
        survivors_on_map = sum(
            1 for a in model.schedule.agents
            if a.__class__.__name__ == "Survivor"
            and not getattr(a, "_picked", False)
            and not getattr(a, "_dead", False)
        )

        survivors_carried = sum(
            1 for a in model.schedule.agents
            if a.__class__.__name__ == "MedicAgent" and getattr(a, "carrying", False)
        )

        survivors_in_queue = sum(len(q) for q in getattr(model, "hospital_queues", {}).values())
        rescued = getattr(model, 'rescued', 0)
        deaths = getattr(model, 'deaths', 0)
        
        # Get emergency statistics
        active_fires = sum(1 for a in model.schedule.agents if "Fire" in a.__class__.__name__)
        active_rubble = sum(1 for a in model.schedule.agents if "Rubble" in a.__class__.__name__)
        fires_extinguished = getattr(model, 'fires_extinguished', 0)
        rubble_cleared = getattr(model, 'rubble_cleared', 0)
        battery_recharges = getattr(model, 'battery_recharges', 0)
        hospital_overflow_events = getattr(model, 'hospital_overflow_events', 0)
        
        # Get agent counts
        drones = sum(1 for a in model.schedule.agents if isinstance(a, DroneAgent))
        medics = sum(1 for a in model.schedule.agents if isinstance(a, MedicAgent))
        trucks = sum(1 for a in model.schedule.agents if isinstance(a, TruckAgent))
        
        # Status info
        is_terminated = getattr(model, 'terminated', False)
        termination_reason = getattr(model, 'termination_reason', '')
        current_tick = getattr(model.schedule, 'steps', 0)
        
        # Calculate rates
        total_survivors = survivors_on_map + survivors_carried + survivors_in_queue + rescued + deaths
        rescue_rate = (rescued / total_survivors * 100) if total_survivors > 0 else 0
        mortality_rate = (deaths / total_survivors * 100) if total_survivors > 0 else 0
        
        status_text = f"TERMINATED: {termination_reason}" if is_terminated else "RUNNING"
        
        return f"""
        <div style="font-family: Times-New-Roman, sans-serif; background: #c074ff; padding: 15px; border-radius: 8px; margin: 10px 0;">
            <h3 style="color: #ffffff; margin: 0 0 15px 0;">🚨 CrisisSim Dashboard - Tick {current_tick}</h3>
            <div style="color: {'#dc3545' if is_terminated else '#28a745'}; font-weight: bold; margin-bottom: 15px;">
                Status: {status_text}
            </div>
            
            <div style="display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 15px; margin-bottom: 15px;">
                <div style="background: white; padding: 12px; border-radius: 6px; border-left: 4px solid #01ff73;">
                    <h4 style="margin: 0 0 8px 0; color: #01ff73;">👥 Survivors ({total_survivors})</h4>
                    <div style="font-size: 13px; line-height: 1.6;">
                        🟡 On Map: {survivors_on_map}<br>
                        🟠 Being Carried: {survivors_carried}<br>
                        ⏳ Hospital Queue: {survivors_in_queue}<br>
                        ✅ Rescued: <span style="color: #28a745;">{rescued}</span><br>
                        💀 Deaths: <span style="color: #dc3545;">{deaths}</span>
                    </div>
                </div>
                
                <div style="background: white; padding: 12px; border-radius: 6px; border-left: 4px solid #fd7e14;">
                    <h4 style="margin: 0 0 8px 0; color: #fd7e14;">🔥 Emergency Response</h4>
                    <div style="font-size: 13px; line-height: 1.6;">
                        🔥 Fires Extinguished: {fires_extinguished}<br>
                        🔥 Active Fires: <span style="color: #dc3545;">{active_fires}</span><br>
                        🧱 Rubble Cleared: {rubble_cleared}<br>
                        🧱 Active Rubble: <span style="color: #6c757d;">{active_rubble}</span><br>
                        ⚠️ Hospital Overflows: {hospital_overflow_events}
                    </div>
                </div>
                
                <div style="background: white; padding: 12px; border-radius: 6px; border-left: 4px solid #030000;">
                    <h4 style="margin: 0 0 8px 0; color: #030000;">🤖 Agent Fleet</h4>
                    <div style="font-size: 13px; line-height: 1.6;">
                        🚁 Drones: {drones}<br>
                        🚑 Medics: {medics}<br>
                        🚒 Trucks: {trucks}<br>
                        🔋 Recharges: {battery_recharges}
                    </div>
                </div>
            </div>
            
            <div style="text-align: center; font-size: 12px; color: #ffffff; border-top: 1px solid #dee2e6; padding-top: 10px;">
                Rescue Rate: {rescue_rate:.1f}% | Mortality Rate: {mortality_rate:.1f}%
            </div>
        </div>
        """

# f"Total survivors: {total}"
class LegendElement(TextElement):
    def __init__(self):
        super().__init__()

    def render(self, model):
        return """
        <div style="font-family: Arial, sans-serif; background: #d86793; padding: 15px; border-radius: 8px; margin: 10px 0;">
            <h3 style="color: #ffffff; margin: 0 0 15px 0;">📋 Entity Legend</h3>
            
            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 20px;">
                <div>
                    <h4 style="color: #ffffff; margin: 0 0 10px 0; font-size: 14px;">🚨 Response Agents</h4>
                    <div style="color: #ffffff;font-size: 12px; line-height: 1.8;">
                        <div><strong>🚁 Drone</strong> - Reconnaissance (cyan, battery indicator)</div>
                        <div><strong>🚑 Medic</strong> - Survivor rescue (green, darker when carrying)</div>
                        <div><strong>🛻 Fire Truck</strong> - Fire suppression & rubble clearing (blue)</div>
                    </div>
                </div>
                
                <div>
                    <h4 style="color: #ffffff; margin: 0 0 10px 0; font-size: 14px;">🏥 Infrastructure & Hazards</h4>
                    <div style="color: #ffffff;font-size: 12px; line-height: 1.8;">
                        <div><strong>➕ Hospital</strong> - Medical treatment facility (red)</div>
                        <div><strong>📦 Depot</strong> - Supply & recharge station (green)</div>
                        <div><strong>🔥 Fire</strong> - Active fire hazard (orange/red, size varies)</div>
                        <div><strong>🪨 Rubble</strong> - Debris blocking paths (brown)</div>
                    </div>
                </div>
            </div>
            
            <div style="margin-top: 15px; padding-top: 15px; border-top: 1px solid #dee2e6;">
                <h4 style="color: #ffffff; margin: 0 0 10px 0; font-size: 14px;">👥 Survivors</h4>
                <div style="color: #ffffff;display: flex; gap: 15px; flex-wrap: wrap; font-size: 12px;">
                    <div><strong>🤕</strong> Normal (healthy)</div>
                    <div><strong>🩹</strong> Being Rescued</div>
                    <div><strong>🚩</strong> Critical Health</div>
                    <div><strong>💀</strong> Deceased</div>
                </div>
            </div>
        </div>
        """

# ---------------- Launch ----------------

def launch(port: int = 8521):
    try:
        # Find an available port
        if not is_port_available(port):
            original_port = port
            port = find_available_port(port)
            print(f"⚠️  Port {original_port} is busy, using port {port} instead")
        
        # Load configuration
        cfg = load_cfg(MAP_PATH)
        width, height = infer_grid_size(cfg, default=(20, 20))
        
        # Create visualization elements
        grid = CanvasGrid(agent_portrayal, width, height, 500, 500)
        
        # Create chart modules for tracking metrics
        rescue_chart = ChartModule([
            {"Label": "Rescued", "Color": "#28a745"},
            {"Label": "Deaths", "Color": "#dc3545"}
        ], data_collector_name="datacollector")
        
        emergency_chart = ChartModule([
            {"Label": "Fires Extinguished", "Color": "#fd7e14"},
            {"Label": "Rubble Cleared", "Color": "#6c757d"},
            {"Label": "Battery Recharges", "Color": "#17a2b8"}
        ], data_collector_name="datacollector")
        
        # Create text elements
        stats_element = CrisisStatsElement()
        legend_element = LegendElement()
        
        # Model parameters
        model_params = {
            "width": UserSettableParameter("slider", "Grid Width", width, 10, 50, 1),
            "height": UserSettableParameter("slider", "Grid Height", height, 10, 50, 1),
            "rng_seed": UserSettableParameter("slider", "Random Seed", SEED, 1, 1000, 1)
        }
        
        # Create model constructor
        def model_constructor(**params):
            return CrisisModel(
                width=params.get("width", width),
                height=params.get("height", height),
                rng_seed=params.get("rng_seed", SEED),
                config=cfg,
                render=True
            )
        
        # Create and launch server
        server = ModularServer(
            model_constructor,
            [stats_element, grid, legend_element, rescue_chart, emergency_chart],
            "CrisisSim - Enhanced Disaster Response Simulation",
            model_params
        )
        
        print(f"🚀 Starting CrisisSim Enhanced GUI (Mesa 1.2.1) at http://127.0.0.1:{port}")
        print(f"📊 Features: Enhanced stats, comprehensive legend, interactive charts")
        print(f"🛑 Press Ctrl+C to stop")
        
        server.port = port
        server.launch()
        
    except KeyboardInterrupt:
        print("\n✅ CrisisSim GUI stopped by user")
    except RuntimeError as e:
        print(f"❌ Error: {e}")
        print("💡 Try closing other applications using network ports or restart your terminal")
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        print("💡 Check if all dependencies are installed and configuration files exist")


if __name__ == "__main__":
    launch(port=8522)  # different port to avoid conflicts
