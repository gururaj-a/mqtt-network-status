# MQTT Endurance Test Tool

## Quick Start

```bash
# 1. Set credentials
export MQTT_USERNAME=wisilica1
export MQTT_PASSWORD=wisilica123
export MQTT_INSECURE=true

# 2. Run test
python mqtt_endurance_improved.py

# 3. Monitor (in another terminal)
tail -f mqtt_endurance_mosquitto.log
```

## What This Tool Does

This script monitors the stability and reliability of MQTT connections by:

- 📡 **Network Monitoring**: Continuously checks TCP connectivity to the broker
- 🔌 **Connection Tracking**: Monitors MQTT client connection state
- 📊 **Metrics Collection**: Tracks disconnections, message rates, and uptime
- ⏱️ **Duration Tracking**: Measures total downtime for network and MQTT disconnections
- 📝 **Detailed Logging**: Records all events with timestamps
- 🔄 **Auto-Reconnect**: Automatically restarts on failures
- 📋 **Comprehensive Summary**: Shows detailed statistics on exit (Ctrl+C)

## Configuration

All settings can be configured via environment variables:

| Variable | Default | Description |
|----------|---------|-------------|
| `MQTT_BROKER` | brokernz.miralogic.com | MQTT broker hostname |
| `MQTT_PORT` | 8883 | MQTT port (8883=TLS, 1883=plain) |
| `MQTT_TOPIC` | # | Topic to subscribe to (# = all) |
| `MQTT_USERNAME` | wisilica1 | MQTT username |
| `MQTT_PASSWORD` | wisilica123 | MQTT password |
| `MQTT_CLIENT_ID` | publisher_test | MQTT client identifier |
| `MQTT_CA_CERT` | (none) | Path to CA certificate for TLS |
| `MQTT_INSECURE` | false | Skip TLS verification (testing only) |

## TLS Configuration

### Option 1: Secure (with CA certificate)

```bash
export MQTT_CA_CERT=/path/to/ca.crt
python mqtt_endurance_improved.py
```

### Option 2: Insecure (testing only)

```bash
export MQTT_INSECURE=true
python mqtt_endurance_improved.py
```

⚠️ **Warning**: `MQTT_INSECURE=true` disables certificate validation. Only use for testing!

## Output

### Console Output

```
[UPTIME 65s] NETWORK=UP | MQTT=UP | NET_DROPS=0 | MQTT_DROPS=1 | MSGS=1247 (12.3/s)
```

Legend:
- **UPTIME**: Seconds since script started
- **NETWORK**: TCP connectivity status
- **MQTT**: MQTT client connection status
- **NET_DROPS**: Number of network disconnections
- **MQTT_DROPS**: Number of MQTT disconnections
- **MSGS**: Total messages received (rate per second)

### Log File

Logs are written to `mqtt_endurance_mosquitto.log` with automatic rotation:
- Max size: 10MB per file
- Keeps: 5 backup files
- Format: `timestamp | level | message`

Example:
```
2026-01-16 10:30:15 | INFO | NETWORK_UP cause=tcp_ok
2026-01-16 10:30:16 | INFO | MQTT_UP (mosquitto_sub started)
2026-01-16 10:35:22 | WARNING | MQTT_DOWN cause=Connection lost total_drops=1
```

## Signal Handling

The script handles shutdown gracefully:

```bash
# Graceful shutdown (Ctrl+C)
^C

# Or send SIGTERM
kill <pid>

# Or send SIGINT
kill -INT <pid>
```

All methods will:
1. Stop the MQTT client
2. Print final statistics
3. Close log files
4. Exit cleanly

## Exit Summary

When you stop the script (Ctrl+C, SIGTERM, or SIGINT), it displays a comprehensive summary:

```
======================================================================
MQTT ENDURANCE TEST SUMMARY
======================================================================

  Total Uptime:                        2h 15m 30s

  Network Disconnections:              3
  Total Network Downtime:              5m 42s
  Network Uptime Percentage:           95.78%
  Average Network Disconnection:       1m 54s

  MQTT Disconnections:                 5
  Total MQTT Downtime:                 12m 18s
  MQTT Uptime Percentage:              90.87%
  Average MQTT Disconnection:          2m 27s

  Total Messages Received:             45,234
  Average Message Rate:                5.56 msg/s

======================================================================
```

### Summary Metrics Explained

**Uptime Metrics:**
- **Total Uptime**: How long the test ran from start to finish
- **Network/MQTT Uptime Percentage**: Percentage of time the connection was active

**Disconnection Metrics:**
- **Disconnections**: Total number of times the connection dropped
- **Total Downtime**: Cumulative time spent disconnected
- **Average Disconnection**: Mean duration per disconnection event

**Message Metrics:**
- **Total Messages Received**: All MQTT messages received during the test
- **Average Message Rate**: Messages per second over the entire test duration

**Important Notes:**
- If the test ends while disconnected, that ongoing downtime is included in the totals
- Network downtime includes DNS failures, TCP connection issues, and timeouts
- MQTT downtime includes broker disconnections, authentication failures, and client crashes

## Troubleshooting

### Connection Fails with TLS Error

```
Error: A TLS error occurred.
```

**Solutions:**
- Set `MQTT_CA_CERT` to valid CA certificate path
- OR set `MQTT_INSECURE=true` (testing only)
- Check port is correct (8883 for TLS, 1883 for plain)

### Script Hangs After Some Time

**Likely cause:** Using old version without stdout handling fix

**Solution:** Use `mqtt_endurance_improved.py`

### Unicode Decode Error

```
Error reading stdout: 'utf-8' codec can't decode byte 0xee in position 109
```

**Cause:** MQTT messages contain binary data or non-UTF-8 encoded text

**Solution:** This has been fixed in the improved version. The script now uses `errors='replace'` to handle invalid UTF-8 bytes gracefully. Invalid characters will be replaced with � in the output, but message counting and monitoring will continue normally

### "mosquitto_sub: command not found"

**Solution:** Install mosquitto-clients:

```bash
# Ubuntu/Debian
sudo apt-get install mosquitto-clients

# macOS
brew install mosquitto

# RHEL/CentOS
sudo yum install mosquitto
```

### High Network Drops

Possible causes:
- Unstable network connection
- Firewall blocking connection
- DNS issues
- Broker maintenance

Check logs for specific error messages.

### High MQTT Drops (but network stable)

Possible causes:
- Broker kicking client (duplicate client ID)
- Authentication failures
- Broker resource limits
- Protocol version mismatch

Check stderr output in logs for broker error messages.

## Performance Notes

- **CPU Usage**: Very low (~0.1% on modern systems)
- **Memory**: ~10-20MB
- **Network**: Minimal (status checks every 5s)
- **Disk**: Up to 60MB for logs (with rotation)

## Running as a Service

### systemd (Linux)

Create `/etc/systemd/system/mqtt-endurance.service`:

```ini
[Unit]
Description=MQTT Endurance Test
After=network.target

[Service]
Type=simple
User=youruser
WorkingDirectory=/path/to/script
Environment="MQTT_USERNAME=wisilica1"
Environment="MQTT_PASSWORD=wisilica123"
Environment="MQTT_INSECURE=true"
ExecStart=/usr/bin/python3 /path/to/mqtt_endurance_improved.py
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
```

Start service:
```bash
sudo systemctl daemon-reload
sudo systemctl start mqtt-endurance
sudo systemctl enable mqtt-endurance  # Start on boot
sudo journalctl -u mqtt-endurance -f  # View logs
```

### Docker

```dockerfile
FROM python:3.11-slim

RUN apt-get update && apt-get install -y mosquitto-clients && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY mqtt_endurance_improved.py .

ENV MQTT_USERNAME=wisilica1
ENV MQTT_PASSWORD=wisilica123
ENV MQTT_INSECURE=true

CMD ["python", "mqtt_endurance_improved.py"]
```

Build and run:
```bash
docker build -t mqtt-endurance .
docker run -e MQTT_USERNAME=user -e MQTT_PASSWORD=pass mqtt-endurance
```

## Comparing Original vs Improved

See `MQTT_SCRIPT_REVIEW.md` for detailed comparison.

**Key fixes in improved version:**
1. ✅ TLS/SSL support
2. ✅ Non-blocking stdout/stderr handling
3. ✅ Log rotation
4. ✅ Environment variable configuration
5. ✅ Message rate tracking
6. ✅ Proper signal handling
7. ✅ Better error reporting

## License

This tool is provided as-is for testing and monitoring MQTT connections.
