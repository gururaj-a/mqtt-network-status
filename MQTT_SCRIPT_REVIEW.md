# MQTT Endurance Test Script - Code Review

## Executive Summary

The original script has **2 critical bugs** that will prevent it from working correctly, plus several security and performance issues. An improved version has been created: `mqtt_endurance_improved.py`

---

## Critical Issues (Must Fix)

### 1. ❌ Missing TLS Configuration (CRITICAL)

**Severity:** CRITICAL - Script will fail to connect
**Location:** `start_mosquitto_sub()` function

**Problem:**
```python
PORT = 8883  # TLS/SSL port
# But mosquitto_sub command has no TLS flags!
```

Port 8883 requires TLS/SSL, but the script doesn't provide:
- CA certificate (`--cafile`)
- Client certificates (if mutual TLS)
- Or `--insecure` flag for testing

**Impact:** Connection will fail with SSL/TLS errors

**Fix:**
```bash
# Option 1: Use proper CA certificate
mosquitto_sub --cafile /path/to/ca.crt ...

# Option 2: Testing only (insecure)
mosquitto_sub --insecure ...
```

---

### 2. ❌ Stdout Pipe Blocking (CRITICAL)

**Severity:** CRITICAL - Process will hang after ~1000 messages
**Location:** `subprocess.Popen()` call

**Problem:**
```python
proc = subprocess.Popen(
    cmd,
    stdout=subprocess.PIPE,  # ⚠️ Captured but NEVER READ
    stderr=subprocess.PIPE,
    text=True
)
```

**Why this is bad:**
- Pipe buffers are typically 64KB
- When buffer fills, `mosquitto_sub` blocks writing
- Script never reads stdout, so buffer never empties
- After ~1000 messages, process hangs indefinitely

**Proof:**
```python
# This will hang after buffer fills:
proc = subprocess.Popen(["cat", "/dev/zero"], stdout=subprocess.PIPE)
# Process blocks because nobody reads stdout
```

**Fix:** Must actively consume stdout in a separate thread:
```python
import threading

def consume_output(pipe):
    for line in iter(pipe.readline, ''):
        pass  # Discard or process

thread = threading.Thread(target=consume_output, args=(proc.stdout,))
thread.daemon = True
thread.start()
```

---

## Security Issues

### 3. 🔒 Hardcoded Credentials

**Severity:** HIGH - Security risk

**Problem:**
```python
USERNAME = "wisilica1"
PASSWORD = "wisilica123"  # Visible in code & process list
```

**Risks:**
- Credentials in source control (git history)
- Visible in process list (`ps aux | grep mosquitto`)
- No separation of config from code

**Fix:**
```python
import os
USERNAME = os.getenv("MQTT_USERNAME")
PASSWORD = os.getenv("MQTT_PASSWORD")

# Usage:
# export MQTT_USERNAME=wisilica1
# export MQTT_PASSWORD=wisilica123
# python script.py
```

---

### 4. 🔒 No Log Rotation

**Severity:** MEDIUM - Resource exhaustion

**Problem:**
```python
logging.basicConfig(filename="mqtt_endurance_mosquitto.log", ...)
# Log file grows forever
```

**Impact:**
- Disk fills up over time
- No log cleanup mechanism
- Can crash the system

**Fix:**
```python
from logging.handlers import RotatingFileHandler

handler = RotatingFileHandler(
    "mqtt_endurance.log",
    maxBytes=10*1024*1024,  # 10MB per file
    backupCount=5           # Keep 5 old files
)
```

---

## Performance Issues

### 5. ⚡ Excessive Network Checks

**Severity:** MEDIUM - Wasteful

**Problem:**
```python
while True:
    net_ok, net_cause = network_check()  # Creates TCP connection every 1 second!
    time.sleep(1)
```

**Impact:**
- Creates new TCP connection every second
- Wastes bandwidth and CPU
- Unnecessary load on broker

**Fix:**
```python
NETWORK_CHECK_INTERVAL = 5  # Check every 5 seconds

if now - last_network_check >= NETWORK_CHECK_INTERVAL:
    net_ok, net_cause = network_check()
    last_network_check = now
```

---

### 6. ⚡ Stderr Reading After Exit

**Severity:** LOW - Potential hang

**Problem:**
```python
if ret is not None:
    stderr = proc.stderr.read().strip()  # Could block if pipe is full
```

**Impact:**
- If mosquitto_sub writes a lot to stderr, pipe buffer fills
- `.read()` might block indefinitely

**Fix:**
Use non-blocking reads or consume stderr in a thread (like stdout)

---

## Missing Features

### 7. 📊 No Message Rate Tracking

**Current:** Only tracks connection drops
**Missing:** Message throughput, latency, QoS metrics

**Suggested Addition:**
```python
messages_received = 0
start_time = time.time()

# In stdout consumer:
messages_received += 1

# In status print:
rate = messages_received / (time.time() - start_time)
print(f"Rate: {rate:.1f} msg/s")
```

---

### 8. 🛑 Limited Signal Handling

**Current:** Only catches `KeyboardInterrupt` (Ctrl+C)
**Missing:** SIGTERM, proper cleanup

**Problem:**
```bash
kill <pid>        # Sends SIGTERM - won't be caught!
systemctl stop    # Sends SIGTERM - won't be caught!
```

**Fix:**
```python
import signal

def signal_handler(signum, frame):
    global shutdown_requested
    shutdown_requested = True

signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)
```

---

## Comparison Table

| Feature | Original | Improved |
|---------|----------|----------|
| TLS Support | ❌ Missing | ✅ Configurable |
| Stdout Handling | ❌ Blocks | ✅ Non-blocking threads |
| Credentials | ❌ Hardcoded | ✅ Environment variables |
| Log Rotation | ❌ No | ✅ 10MB rotation |
| Network Check | ⚠️ Every 1s | ✅ Every 5s |
| Signal Handling | ⚠️ Ctrl+C only | ✅ SIGTERM/SIGINT |
| Message Tracking | ❌ No | ✅ Count & rate |
| Error Details | ⚠️ Limited | ✅ Queue-based |
| Resource Cleanup | ⚠️ Basic | ✅ Comprehensive |

---

## Usage Examples

### Original Script
```bash
# Will likely fail due to TLS issues
python mqtt_endurance.py
```

### Improved Script

**Option 1: With CA Certificate (Recommended)**
```bash
export MQTT_USERNAME=wisilica1
export MQTT_PASSWORD=wisilica123
export MQTT_CA_CERT=/path/to/ca.crt
python mqtt_endurance_improved.py
```

**Option 2: Insecure Mode (Testing Only)**
```bash
export MQTT_USERNAME=wisilica1
export MQTT_PASSWORD=wisilica123
export MQTT_INSECURE=true
python mqtt_endurance_improved.py
```

**Option 3: Custom Configuration**
```bash
export MQTT_BROKER=test.mosquitto.org
export MQTT_PORT=1883
export MQTT_TOPIC=test/#
export MQTT_USERNAME=testuser
export MQTT_PASSWORD=testpass
python mqtt_endurance_improved.py
```

---

## Testing Checklist

Before running in production:

- [ ] Verify TLS certificates are valid
- [ ] Test with `--insecure` first to confirm connectivity
- [ ] Check disk space for logs (50MB recommended minimum)
- [ ] Verify mosquitto_sub is installed (`which mosquitto_sub`)
- [ ] Test signal handling (`kill -TERM <pid>`)
- [ ] Monitor for 1 hour to ensure no hangs
- [ ] Check log rotation is working
- [ ] Verify message rates are tracked correctly

---

## Quick Migration Guide

1. **Install improved script:**
   ```bash
   cp mqtt_endurance_improved.py mqtt_endurance.py
   ```

2. **Set environment variables:**
   ```bash
   export MQTT_USERNAME=wisilica1
   export MQTT_PASSWORD=wisilica123
   export MQTT_INSECURE=true  # Or set MQTT_CA_CERT
   ```

3. **Run:**
   ```bash
   python mqtt_endurance_improved.py
   ```

4. **Monitor:**
   ```bash
   tail -f mqtt_endurance_mosquitto.log
   ```

---

## Summary

**The original script has 2 critical bugs that must be fixed:**

1. **Missing TLS configuration** - Will fail to connect to port 8883
2. **Stdout pipe blocking** - Will hang after ~1000 messages

**Recommendation:** Use `mqtt_endurance_improved.py` which fixes all issues and adds:
- Proper TLS support
- Non-blocking I/O
- Message rate tracking
- Better error handling
- Log rotation
- Environment-based configuration

**Estimated effort to fix original:** 2-3 hours
**Estimated effort to use improved version:** 5 minutes
