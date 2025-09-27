#!/usr/bin/env python

# This script is a modified version of linetest.py.
# The original Tkinter GUI has been removed.
# It now sends all calculated vehicle data to a Node.js server for a web dashboard.

import glob
import os
import sys
import time
import json
import math
import requests # Make sure to install this: pip install requests
from datetime import datetime

try:
    sys.path.append(glob.glob('../carla/dist/carla-*%d.%d-%s.egg' % (
        sys.version_info.major,
        sys.version_info.minor,
        'win-amd64' if os.name == 'nt' else 'linux-x86_64'))[0])
except IndexError:
    pass

import carla
from carla import VehicleLightState as vls
import argparse
import logging
from numpy import random

# --- Configuration for Dashboard Connection ---
# This URL must match the endpoint on your server.js file
SERVER_URL = 'https://carla-platooning-dashboard.onrender.com/'
# How often to send data to the dashboard (in seconds)
UPDATE_FREQUENCY = 1.0 
# ---------------------------------------------


def get_actor_blueprints(world, filter, generation):
    bps = world.get_blueprint_library().filter(filter)
    if generation.lower() == "all":
        return bps
    if len(bps) == 1:
        return bps
    try:
        int_generation = int(generation)
        if int_generation in [1, 2]:
            bps = [x for x in bps if int(x.get_attribute('generation')) == int_generation]
            return bps
        else:
            print("   Warning! Actor Generation is not valid. No actor will be spawned.")
            return []
    except:
        print("   Warning! Actor Generation is not valid. No actor will be spawned.")
        return []

# --- All your original helper and calculation functions remain the same ---

def enhanced_platoon_detection(vehicle, vehicles_list, world):
    vehicle_location = vehicle.get_location()
    vehicle_velocity = vehicle.get_velocity()
    vehicle_speed = 3.6 * math.sqrt(vehicle_velocity.x**2 + vehicle_velocity.y**2 + vehicle_velocity.z**2)
    vehicle_transform = vehicle.get_transform()
    map = world.get_map()
    waypoint = map.get_waypoint(vehicle_location)
    vehicle_lane_id = waypoint.lane_id
    forward_vector = vehicle_transform.get_forward_vector()
    
    potential_platoon = []
    leader_vehicle = None
    position_in_platoon = 1 # Leader is 1

    for other_vehicle_id in vehicles_list:
        if other_vehicle_id != vehicle.id:
            try:
                other_vehicle = world.get_actor(other_vehicle_id)
                other_location = other_vehicle.get_location()
                other_waypoint = map.get_waypoint(other_location)
                
                if vehicle_lane_id != other_waypoint.lane_id:
                    continue

                distance = vehicle_location.distance(other_location)
                if distance < 45.0:
                    relative_position = other_location - vehicle_location
                    dot_product_with_forward = forward_vector.x * relative_position.x + forward_vector.y * relative_position.y
                    
                    # Check for alignment and speed similarity
                    # (Simplified from your original for this example)
                    # You can keep your more complex logic here.
                    other_velocity = other_vehicle.get_velocity()
                    other_speed = 3.6 * math.sqrt(other_velocity.x**2 + other_velocity.y**2 + other_velocity.z**2)
                    speed_diff = abs(vehicle_speed - other_speed)
                    
                    if speed_diff < 15.0:
                        is_front = dot_product_with_forward > 0
                        potential_platoon.append({
                            'vehicle': other_vehicle, 'distance': distance, 'is_front': is_front
                        })
                        if is_front and (leader_vehicle is None or distance < leader_vehicle['distance']):
                            leader_vehicle = {'vehicle': other_vehicle, 'distance': distance}

            except Exception:
                continue
    
    potential_platoon.sort(key=lambda x: x['distance'])
    is_platooning = len(potential_platoon) > 0 and any(v['is_front'] for v in potential_platoon)
    
    # Determine position in platoon (simplified)
    if is_platooning:
        front_vehicles = sorted([v for v in potential_platoon if v['is_front']], key=lambda x: x['distance'])
        position_in_platoon = len(front_vehicles) + 1

    return is_platooning, potential_platoon, vehicle_lane_id, position_in_platoon

def improved_fuel_calculation(speed_kmh, acceleration, vehicle_mass=1500):
    if speed_kmh <= 0: return 0.5
    speed_ms = speed_kmh / 3.6
    rolling_power = 0.015 * vehicle_mass * 9.81 * speed_ms
    aero_power = 0.5 * 1.2 * 0.3 * 2.2 * speed_ms**3
    accel_power = max(0, vehicle_mass * acceleration * speed_ms)
    eta = 0.25
    if acceleration > 0.5: eta *= 0.8
    fuel_rate = ((rolling_power + aero_power + accel_power) / eta) / 34.2 * 3.6
    fuel_consumption = fuel_rate / speed_kmh * 100 if speed_kmh > 0 else 0
    return max(3.0, min(25.0, fuel_consumption))

def calculate_co2_emission(fuel_consumption_l_per_100km):
    return (fuel_consumption_l_per_100km / 100) * 2310

def calculate_efficiency_score(speed, fuel_consumption, is_platooning):
    base_score = 50
    speed_factor = 10 * (1 - min(1, abs(speed - 80) / 50))
    fuel_factor = 20 * (1 - min(1, fuel_consumption / 15))
    platooning_bonus = 20 if is_platooning else 0
    score = base_score + speed_factor + fuel_factor + platooning_bonus
    return max(0, min(100, score))


def main():
    argparser = argparse.ArgumentParser(description=__doc__)
    # Add all your original arguments
    argparser.add_argument('--host', default='127.0.0.1')
    argparser.add_argument('-p', '--port', default=2000, type=int)
    argparser.add_argument('-n', '--number-of-vehicles', default=50, type=int)
    argparser.add_argument('--tm-port', default=8000, type=int)
    argparser.add_argument('--asynch', action='store_true')
    # ... (add any other args from your original script)
    args = argparser.parse_args()

    logging.basicConfig(format='%(levelname)s: %(message)s', level=logging.INFO)
    vehicles_list = []
    platoon_data = {} # To store previous speed for acceleration calculation
    
    client = carla.Client(args.host, args.port)
    client.set_timeout(10.0)

    try:
        world = client.get_world()
        traffic_manager = client.get_trafficmanager(args.tm_port)
        traffic_manager.set_global_distance_to_leading_vehicle(5.0)
        traffic_manager.global_percentage_speed_difference(10.0)
        
        settings = world.get_settings()
        if not args.asynch:
            settings.synchronous_mode = True
            settings.fixed_delta_seconds = 0.05
        world.apply_settings(settings)

        blueprints = world.get_blueprint_library().filter('vehicle.*')
        blueprints = [x for x in blueprints if int(x.get_attribute('number_of_wheels')) == 4]
        blueprints = sorted(blueprints, key=lambda bp: bp.id)
        spawn_points = world.get_map().get_spawn_points()
        random.shuffle(spawn_points)

        SpawnActor = carla.command.SpawnActor
        SetAutopilot = carla.command.SetAutopilot
        FutureActor = carla.command.FutureActor

        batch = []
        for n, transform in enumerate(spawn_points):
            if n >= args.number_of_vehicles:
                break
            blueprint = random.choice(blueprints)
            blueprint.set_attribute('role_name', 'autopilot')
            batch.append(SpawnActor(blueprint, transform).then(SetAutopilot(FutureActor, True, traffic_manager.get_port())))

        for response in client.apply_batch_sync(batch, True):
            if not response.error:
                vehicles_list.append(response.actor_id)

        print(f'Spawned {len(vehicles_list)} vehicles. Starting data transmission to dashboard...')
        
        last_update_time = time.time()

        while True:
            if not args.asynch:
                world.tick()
            else:
                world.wait_for_tick()

            # --- Check if it's time to send an update ---
            current_time = time.time()
            if current_time - last_update_time < UPDATE_FREQUENCY:
                continue # Skip this frame if it's too soon
            
            last_update_time = current_time
            
            # --- This is the new data gathering part ---
            all_vehicles_data_for_payload = []
            timestamp = datetime.utcnow().isoformat() + "Z"

            for vehicle_id in vehicles_list:
                try:
                    vehicle = world.get_actor(vehicle_id)
                    velocity = vehicle.get_velocity()
                    speed = 3.6 * math.sqrt(velocity.x**2 + velocity.y**2 + velocity.z**2)
                    
                    prev_speed = platoon_data.get(vehicle_id, {}).get('prev_speed', speed)
                    prev_time = platoon_data.get(vehicle_id, {}).get('prev_time', current_time)
                    dt = current_time - prev_time
                    acceleration = (speed - prev_speed) / dt if dt > 0.01 else 0
                    
                    platoon_data[vehicle_id] = {'prev_speed': speed, 'prev_time': current_time}

                    is_platooning, platoon_members, current_lane, pos_in_platoon = enhanced_platoon_detection(vehicle, vehicles_list, world)
                    
                    distance_to_leader = 0
                    role = 'solo'
                    if is_platooning and platoon_members:
                        front_vehicles = [m for m in platoon_members if m['is_front']]
                        if front_vehicles:
                            distance_to_leader = min(m['distance'] for m in front_vehicles)
                            role = 'follower'
                        else:
                            role = 'leader'

                    fuel_consumption = improved_fuel_calculation(speed, acceleration)
                    platoon_size = len(platoon_members) + 1 if is_platooning else 1
                    fuel_savings = 0

                    if is_platooning:
                        reduction = 0.15 # Assume a 15% reduction for simplicity
                        fuel_savings = fuel_consumption * reduction
                        fuel_consumption *= (1 - reduction)
                    
                    co2_emission = calculate_co2_emission(fuel_consumption)
                    efficiency_score = calculate_efficiency_score(speed, fuel_consumption, is_platooning)
                    
                    # Create a dictionary for this vehicle.
                    # The keys MUST EXACTLY match what server.js and index.html expect.
                    vehicle_dict = {
                        'vehicle_id': str(vehicle_id),
                        'speed': speed,
                        'fuel_consumption': fuel_consumption,
                        'co2_emission': co2_emission,
                        'platooning_status': 'on' if is_platooning else 'off',
                        'platoon_size': platoon_size,
                        'acceleration': acceleration,
                        'distance_to_leader': distance_to_leader,
                        'efficiency_score': efficiency_score,
                        'current_lane': current_lane,
                        'role': role,
                        'fuel_savings': fuel_savings,
                        'platoon_id': f"platoon_lane_{current_lane}", # Simplified platoon ID
                        'position_in_platoon': pos_in_platoon
                    }
                    all_vehicles_data_for_payload.append(vehicle_dict)

                except Exception as e:
                    # Silently ignore actors that might have been destroyed
                    continue
            
            # --- This is the new data sending part ---
            if all_vehicles_data_for_payload:
                payload = {
                    "timestamp": timestamp,
                    "vehicles": all_vehicles_data_for_payload
                }
                try:
                    # Send the data as a POST request to our server
                    response = requests.post(SERVER_URL, json=payload, headers={'Content-Type': 'application/json'})
                    print(f"Sent data for {len(all_vehicles_data_for_payload)} vehicles. Server responded: {response.status_code}")
                except requests.exceptions.ConnectionError:
                    print(f"Error: Could not connect to the server at {SERVER_URL}. Is it running?")

    finally:
        print('\nDestroying actors and cleaning up.')
        client.apply_batch([carla.command.DestroyActor(x) for x in vehicles_list])
        # Restore synchronous mode
        settings = world.get_settings()
        settings.synchronous_mode = False
        settings.fixed_delta_seconds = None
        world.apply_settings(settings)
        print('Done.')

if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nCancelled by user. Bye!')
