# aws-connector

Minimal CLI to start, stop, and terminate EC2 instances. Built for developers
who want fast access to cloud compute without surprise AWS bills.

## Requirements

- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- AWS credentials configured (`aws configure` or environment variables)
- An EC2 key pair, security group, and AMI ID

## Setup

```bash
git clone https://github.com/yourname/aws-connector
cd aws-connector
cp config.example.yaml config.yaml
# edit config.yaml with your key pair, AMI, security group, etc.
```

## Usage

```bash
uv run main.py start           # launch instance (default size from config)
uv run main.py start large     # launch a specific size
uv run main.py status          # show state + live cost estimate
uv run main.py ssh             # SSH into running instance
uv run main.py ip              # print public IP
uv run main.py stop            # stop instance (compute free, EBS billed)
uv run main.py terminate       # destroy instance → all costs $0
uv run main.py --help          # list all commands
uv run main.py start --help    # help for a specific command
```

No `uv sync` needed — dependencies are declared inline and installed
automatically on first run.

## Sizes

Defined in `config.yaml`. Defaults use t3 (x86). Swap to t4g (ARM Graviton2)
for ~15% lower cost.

| size   | default type | $/hr    | $/day  |
|--------|-------------|---------|--------|
| nano   | t3.nano     | $0.0052 | ~$0.12 |
| small  | t3.small    | $0.0208 | ~$0.50 |
| medium | t3.medium   | $0.0416 | ~$1.00 |
| large  | t3.large    | $0.0832 | ~$2.00 |
| xlarge | t3.xlarge   | $0.1664 | ~$4.00 |

Prices are approximate us-east-1 on-demand. Edit `config.yaml` to change
instance types or add new sizes.

## Cost control

| command     | compute cost | EBS cost | data     |
|-------------|-------------|----------|----------|
| `stop`      | $0          | billed   | safe     |
| `terminate` | $0          | $0       | **lost** |

- **stop** when you're done for the day — compute stops billing immediately,
  EBS (~$0.08/GB/month) keeps your data intact for next time.
- **terminate** when you no longer need the data — everything is destroyed and
  all costs drop to $0. Requires typing `terminate` to confirm.

## Config

| key                 | required | description                              |
|---------------------|----------|------------------------------------------|
| `region`            | yes      | AWS region (e.g. `us-east-1`)            |
| `ami_id`            | yes      | AMI to launch                            |
| `key_name`          | yes      | EC2 key pair name                        |
| `key_path`          | yes      | Local path to `.pem` file                |
| `ssh_user`          | yes      | SSH user (`ec2-user`, `ubuntu`, etc.)    |
| `security_group_id` | yes      | SG with port 22 open from your IP       |
| `subnet_id`         | no       | Specific subnet (default VPC if omitted) |
| `default_size`      | no       | Size when none is specified (default: `small`) |
| `instance_name`     | no       | Name tag applied to the instance         |
| `sizes`             | no       | Map of size names → instance types       |

`config.yaml` is gitignored. Never commit it.

## AWS credentials

The standard boto3 credential chain is used — whichever you already have set up:

```bash
aws configure                  # stores in ~/.aws/credentials
# or
export AWS_ACCESS_KEY_ID=...
export AWS_SECRET_ACCESS_KEY=...
export AWS_DEFAULT_REGION=us-east-1
```
