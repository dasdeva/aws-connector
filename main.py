#!/usr/bin/env -S uv run
# /// script
# requires-python = ">=3.9"
# dependencies = ["boto3", "pyyaml", "typer"]
# ///
"""
aws-connector: Minimal EC2 manager for cost-conscious developers.

Usage:
    python main.py start [size]   Launch new or start stopped instance
    python main.py stop           Stop instance (compute free, EBS charges remain)
    python main.py terminate      Terminate instance (all costs $0, DATA LOST)
    python main.py ssh            SSH into running instance
    python main.py status         Show state and cost estimate
    python main.py ip             Print public IP
"""

import os
import sys
import json
import time
from pathlib import Path

import boto3
import yaml
import typer

CONFIG_FILE = "config.yaml"
STATE_FILE = ".state.json"

# Approximate on-demand prices USD/hr (us-east-1). Adjust for your region.
HOURLY_COST = {
    "t3.nano":    0.0052,
    "t3.micro":   0.0104,
    "t3.small":   0.0208,
    "t3.medium":  0.0416,
    "t3.large":   0.0832,
    "t3.xlarge":  0.1664,
    "t4g.nano":   0.0042,
    "t4g.micro":  0.0084,
    "t4g.small":  0.0168,
    "t4g.medium": 0.0336,
    "t4g.large":  0.0672,
    "t4g.xlarge": 0.1344,
}

app = typer.Typer(help="Minimal EC2 manager for cost-conscious developers.")


# ---------------------------------------------------------------------------
# Config / State
# ---------------------------------------------------------------------------

def load_config():
    if not Path(CONFIG_FILE).exists():
        sys.exit(
            f"Error: {CONFIG_FILE} not found.\n"
            f"Copy config.example.yaml → config.yaml and fill in your values."
        )
    with open(CONFIG_FILE) as f:
        return yaml.safe_load(f)


def load_state():
    if Path(STATE_FILE).exists():
        with open(STATE_FILE) as f:
            return json.load(f)
    return {}


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


# ---------------------------------------------------------------------------
# AWS helpers
# ---------------------------------------------------------------------------

def ec2_client(config):
    return boto3.client("ec2", region_name=config["region"])


def get_instance(ec2, instance_id):
    resp = ec2.describe_instances(InstanceIds=[instance_id])
    return resp["Reservations"][0]["Instances"][0]


def wait_for(ec2, instance_id, target, timeout=180):
    print(f"Waiting for '{target}'", end="", flush=True)
    deadline = time.time() + timeout
    while time.time() < deadline:
        state = get_instance(ec2, instance_id)["State"]["Name"]
        if state == target:
            print(" done.")
            return
        print(".", end="", flush=True)
        time.sleep(5)
    print(f"\nTimeout: instance did not reach '{target}' within {timeout}s.")
    sys.exit(1)


def cost_line(instance_type):
    c = HOURLY_COST.get(instance_type)
    if c:
        return f"~${c:.4f}/hr  ~${c*24:.3f}/day  ~${c*24*30:.2f}/mo"
    return "(cost unknown — update HOURLY_COST in main.py)"


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

@app.command()
def status():
    """Show state and estimated cost"""
    config = load_config()
    state = load_state()
    if not state.get("instance_id"):
        print("No instance tracked. Run 'start' to launch one.")
        return
    ec2 = ec2_client(config)
    inst = get_instance(ec2, state["instance_id"])
    itype  = inst["InstanceType"]
    istate = inst["State"]["Name"]
    ip     = inst.get("PublicIpAddress", "none")

    print(f"Instance : {state['instance_id']}")
    print(f"Type     : {itype}")
    print(f"State    : {istate}")
    print(f"IP       : {ip}")

    if istate == "running":
        print(f"Cost     : {cost_line(itype)}")
    elif istate == "stopped":
        ebs_gb = sum(
            b["Ebs"]["VolumeSize"]
            for b in inst.get("BlockDeviceMappings", [])
            if "Ebs" in b
        )
        daily = ebs_gb * 0.08 / 30
        print(f"EBS cost : ~${daily:.4f}/day ({ebs_gb} GB at $0.08/GB/mo)")
        print("Tip      : run 'terminate' to drop all costs to $0 (data lost)")


@app.command()
def start(size: str = typer.Argument(None, help="Instance size: nano/small/medium/large/xlarge")):
    """Launch new or start stopped instance"""
    config = load_config()
    state = load_state()
    ec2 = ec2_client(config)

    # Resume a stopped instance if we have one
    if state.get("instance_id"):
        inst = get_instance(ec2, state["instance_id"])
        istate = inst["State"]["Name"]
        if istate == "running":
            print(f"Already running. IP: {inst.get('PublicIpAddress')}")
            return
        if istate == "stopped":
            print(f"Starting stopped instance {state['instance_id']}...")
            ec2.start_instances(InstanceIds=[state["instance_id"]])
            wait_for(ec2, state["instance_id"], "running")
            inst = get_instance(ec2, state["instance_id"])
            print(f"IP: {inst.get('PublicIpAddress')}")
            return
        if istate not in ("terminated", "shutting-down"):
            typer.echo(f"Instance is '{istate}' — cannot start right now.", err=True)
            raise typer.Exit(1)
        # Terminated: fall through to launch a fresh one

    # Resolve size → instance type
    sizes = config.get("sizes", {})
    size  = size or config.get("default_size", "small")
    itype = sizes.get(size)
    if not itype:
        typer.echo(f"Unknown size '{size}'. Available: {', '.join(sizes.keys())}", err=True)
        raise typer.Exit(1)

    print(f"Launching {itype}  ({cost_line(itype)})")

    run_kwargs = dict(
        ImageId=config["ami_id"],
        InstanceType=itype,
        KeyName=config["key_name"],
        MinCount=1,
        MaxCount=1,
        TagSpecifications=[{
            "ResourceType": "instance",
            "Tags": [{"Key": "Name", "Value": config.get("instance_name", "aws-connector")}],
        }],
    )
    if config.get("security_group_id"):
        run_kwargs["SecurityGroupIds"] = [config["security_group_id"]]
    if config.get("subnet_id"):
        run_kwargs["SubnetId"] = config["subnet_id"]

    resp = ec2.run_instances(**run_kwargs)
    instance_id = resp["Instances"][0]["InstanceId"]
    save_state({"instance_id": instance_id})
    print(f"Instance ID: {instance_id}")

    wait_for(ec2, instance_id, "running")
    inst = get_instance(ec2, instance_id)
    print(f"IP: {inst.get('PublicIpAddress', '(pending — try `ip` in a moment)')}")


@app.command()
def stop():
    """Stop instance (compute free, EBS charges remain)"""
    config = load_config()
    state = load_state()
    if not state.get("instance_id"):
        typer.echo("No instance tracked.", err=True)
        raise typer.Exit(1)
    ec2 = ec2_client(config)
    inst = get_instance(ec2, state["instance_id"])
    if inst["State"]["Name"] != "running":
        typer.echo(f"Instance is '{inst['State']['Name']}', not running.", err=True)
        raise typer.Exit(1)
    print(f"Stopping {state['instance_id']}...")
    ec2.stop_instances(InstanceIds=[state["instance_id"]])
    wait_for(ec2, state["instance_id"], "stopped")
    inst = get_instance(ec2, state["instance_id"])
    ebs_gb = sum(
        b["Ebs"]["VolumeSize"]
        for b in inst.get("BlockDeviceMappings", [])
        if "Ebs" in b
    )
    print(f"Stopped. Compute cost: $0. EBS ({ebs_gb} GB) ~${ebs_gb*0.08/30:.4f}/day.")
    print("Run 'terminate' to bring all costs to $0 (data lost).")


@app.command()
def terminate():
    """Terminate instance (all costs $0, DATA LOST)"""
    config = load_config()
    state = load_state()
    if not state.get("instance_id"):
        typer.echo("No instance tracked.", err=True)
        raise typer.Exit(1)
    ec2 = ec2_client(config)
    inst = get_instance(ec2, state["instance_id"])
    istate = inst["State"]["Name"]

    if istate in ("terminated", "shutting-down"):
        print(f"Instance already {istate}.")
        save_state({})
        return

    print(f"WARNING: terminating {state['instance_id']} ({inst['InstanceType']}, {istate})")
    print("All data on this instance will be PERMANENTLY DESTROYED.")
    confirm = input("Type 'terminate' to confirm, anything else to cancel: ").strip()
    if confirm != "terminate":
        print("Aborted.")
        return

    ec2.terminate_instances(InstanceIds=[state["instance_id"]])
    print("Termination initiated. All AWS costs for this instance will drop to $0.")
    save_state({})


@app.command()
def ssh():
    """SSH into running instance"""
    config = load_config()
    state = load_state()
    if not state.get("instance_id"):
        typer.echo("No instance tracked. Run 'start' first.", err=True)
        raise typer.Exit(1)
    ec2 = ec2_client(config)
    inst = get_instance(ec2, state["instance_id"])
    if inst["State"]["Name"] != "running":
        typer.echo(f"Instance is '{inst['State']['Name']}', not running.", err=True)
        raise typer.Exit(1)
    ip = inst.get("PublicIpAddress")
    if not ip:
        typer.echo("No public IP yet. Wait a moment and try again.", err=True)
        raise typer.Exit(1)
    user     = config.get("ssh_user", "ec2-user")
    key_path = config.get("key_path")
    cmd = ["ssh", "-o", "StrictHostKeyChecking=no"]
    if key_path:
        cmd += ["-i", os.path.expanduser(key_path)]
    cmd.append(f"{user}@{ip}")
    os.execvp("ssh", cmd)


@app.command()
def ip():
    """Print public IP"""
    config = load_config()
    state = load_state()
    if not state.get("instance_id"):
        typer.echo("No instance tracked.", err=True)
        raise typer.Exit(1)
    ec2 = ec2_client(config)
    inst = get_instance(ec2, state["instance_id"])
    print(inst.get("PublicIpAddress") or "No public IP (instance may be stopped)")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app()
