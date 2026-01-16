#!/usr/bin/env python3
"""
MQTT Endurance Test - Improved Version

Enhancements:
- TLS/SSL support with proper configuration
- Non-blocking stdout/stderr handling
- Log rotation
- Environment variable support for credentials
- Message rate tracking
- Signal handling (SIGTERM, SIGINT)
- Network check optimization
- Better error handling and resource cleanup
- Disconnection duration tracking (network & MQTT)
- Comprehensive summary statistics on exit
- Graceful handling of non-UTF-8 MQTT messages (binary data)
"""

import subprocess
import time
import socket
import logging
import os
import signal
import threading
import queue
from datetime import datetime
from logging.handlers import RotatingFileHandler

# ========== CONFIG ==========
BROKER = os.getenv("MQTT_BROKER", "brokernz.miralogic.com")
PORT = int(os.getenv("MQTT_PORT", "8883"))
TOPIC = os.getenv("MQTT_TOPIC", "#")

USERNAME = os.getenv("MQTT_USERNAME", "wisilica1")
PASSWORD = os.getenv("MQTT_PASSWORD", "wisilica123")
CLIENT_ID = os.getenv("MQTT_CLIENT_ID", "publisher_test")

# TLS Configuration
USE_TLS = PORT == 8883
CA_CERT_FILE = os.getenv("MQTT_CA_CERT", "")  # Path to CA certificate
INSECURE_TLS = os.getenv("MQTT_INSECURE", "false").lower() == "true"

NETWORK_TIMEOUT = 3
STATUS_PRINT_INTERVAL = 5
NETWORK_CHECK_INTERVAL = 5  # Check network every 5s instead of 1s
RESTART_DELAY = 3
# ============================

# ---------- LOGGING ----------
handler = RotatingFileHandler(
    "mqtt_endurance_mosquitto.log",
    maxBytes=10 * 1024 * 1024,  # 10MB
    backupCount=5
)
handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))

logging.basicConfig(
    level=logging.INFO,
    handlers=[handler, logging.StreamHandler()]  # Log to both file and console
)

logger = logging.getLogger(__name__)

# ---------- GLOBALS ----------
start_time = time.time()
network_connected = False
mqtt_connected = False
network_drops = 0
mqtt_drops = 0
messages_received = 0
shutdown_requested = False

# Disconnection duration tracking
network_disconnect_start = None
mqtt_disconnect_start = None
total_network_disconnect_duration = 0.0
total_mqtt_disconnect_duration = 0.0


def uptime():
    """Return uptime in seconds."""
    return int(time.time() - start_time)


def format_duration(seconds):
    """
    Format duration in seconds to human-readable format.
    Returns: Formatted string like "2h 15m 30s" or "45m 12s" or "23s"
    """
    if seconds < 60:
        return f"{seconds:.1f}s"

    minutes = int(seconds // 60)
    remaining_seconds = int(seconds % 60)

    if minutes < 60:
        return f"{minutes}m {remaining_seconds}s"

    hours = int(minutes // 60)
    remaining_minutes = int(minutes % 60)

    return f"{hours}h {remaining_minutes}m {remaining_seconds}s"


def network_check():
    """
    Check network connectivity to MQTT broker.
    Returns: (is_connected: bool, status_message: str)
    """
    try:
        socket.getaddrinfo(BROKER, PORT)
    except socket.gaierror as e:
        return False, f"dns_failure({e})"

    try:
        with socket.create_connection((BROKER, PORT), timeout=NETWORK_TIMEOUT):
            return True, "tcp_ok"
    except socket.timeout:
        return False, "tcp_timeout"
    except OSError as e:
        return False, f"tcp_error({e})"


def consume_pipe(pipe, pipe_name, output_queue):
    """
    Thread function to consume subprocess output pipes.
    Prevents pipe buffer from filling and blocking the process.
    """
    try:
        for line in iter(pipe.readline, ''):
            if line:
                output_queue.put((pipe_name, line.strip()))
                if pipe_name == "stdout":
                    global messages_received
                    messages_received += 1
    except UnicodeDecodeError as e:
        logger.warning(
            f"Encoding error in {pipe_name} at position {e.start}: {e.reason}. "
            "MQTT message may contain binary data."
        )
    except Exception as e:
        logger.error(f"Error reading {pipe_name}: {e}")
    finally:
        pipe.close()


def start_mosquitto_sub():
    """
    Start mosquitto_sub subprocess with proper TLS configuration.
    Returns: (process, stdout_queue, threads)
    """
    cmd = [
        "mosquitto_sub",
        "-h", BROKER,
        "-p", str(PORT),
        "-u", USERNAME,
        "-P", PASSWORD,
        "-i", CLIENT_ID,
        "-t", TOPIC,
        "-v",  # Verbose: print topic name
        "-d"   # Debug messages to stderr
    ]

    # Add TLS configuration if needed
    if USE_TLS:
        if CA_CERT_FILE and os.path.exists(CA_CERT_FILE):
            cmd.extend(["--cafile", CA_CERT_FILE])
            logger.info(f"Using CA certificate: {CA_CERT_FILE}")
        elif INSECURE_TLS:
            cmd.append("--insecure")
            logger.warning("WARNING: Using --insecure mode (no certificate validation)")
        else:
            logger.error(
                "ERROR: TLS enabled but no CA certificate provided. "
                "Set MQTT_CA_CERT or MQTT_INSECURE=true"
            )
            return None, None, None

    logger.info(f"Starting MQTT subscriber: {' '.join(cmd[:6])}...")  # Don't log password

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            errors='replace',  # Replace invalid UTF-8 bytes with �
            bufsize=1  # Line buffered
        )

        # Create queue and threads to consume output
        output_queue = queue.Queue()

        stdout_thread = threading.Thread(
            target=consume_pipe,
            args=(proc.stdout, "stdout", output_queue),
            daemon=True
        )
        stderr_thread = threading.Thread(
            target=consume_pipe,
            args=(proc.stderr, "stderr", output_queue),
            daemon=True
        )

        stdout_thread.start()
        stderr_thread.start()

        return proc, output_queue, (stdout_thread, stderr_thread)

    except Exception as e:
        logger.error(f"Failed to start mosquitto_sub: {e}")
        return None, None, None


def signal_handler(signum, frame):
    """Handle shutdown signals gracefully."""
    global shutdown_requested
    logger.info(f"Received signal {signum}. Shutting down...")
    shutdown_requested = True


def main():
    """Main monitoring loop."""
    global network_connected, mqtt_connected, network_drops, mqtt_drops, messages_received
    global network_disconnect_start, mqtt_disconnect_start
    global total_network_disconnect_duration, total_mqtt_disconnect_duration

    # Register signal handlers
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    last_status_print = 0
    last_network_check = 0
    proc = None
    output_queue = None
    threads = None
    last_msg_count = 0

    logger.info("=" * 60)
    logger.info("MQTT Endurance Test Started")
    logger.info(f"Broker: {BROKER}:{PORT}")
    logger.info(f"Topic: {TOPIC}")
    logger.info(f"Client ID: {CLIENT_ID}")
    logger.info(f"TLS: {'Enabled' if USE_TLS else 'Disabled'}")
    logger.info("=" * 60)

    try:
        while not shutdown_requested:
            now = time.time()

            # ---- Network monitoring (every N seconds) ----
            if now - last_network_check >= NETWORK_CHECK_INTERVAL:
                net_ok, net_cause = network_check()
                last_network_check = now

                if net_ok and not network_connected:
                    # Network reconnected
                    network_connected = True
                    if network_disconnect_start is not None:
                        # Calculate disconnection duration
                        disconnect_duration = now - network_disconnect_start
                        total_network_disconnect_duration += disconnect_duration
                        logger.info(
                            f"NETWORK_UP cause={net_cause} "
                            f"(was down for {format_duration(disconnect_duration)})"
                        )
                        network_disconnect_start = None
                    else:
                        logger.info(f"NETWORK_UP cause={net_cause}")
                elif not net_ok and network_connected:
                    # Network disconnected
                    network_connected = False
                    network_drops += 1
                    network_disconnect_start = now
                    logger.error(
                        f"NETWORK_DOWN cause={net_cause} total_drops={network_drops}"
                    )
            else:
                # Use cached network status between checks
                net_ok = network_connected

            # ---- MQTT process supervision ----
            if proc is None and net_ok and not shutdown_requested:
                proc, output_queue, threads = start_mosquitto_sub()
                if proc:
                    # MQTT connected
                    if mqtt_disconnect_start is not None:
                        # Calculate disconnection duration
                        disconnect_duration = now - mqtt_disconnect_start
                        total_mqtt_disconnect_duration += disconnect_duration
                        logger.info(
                            f"MQTT_UP (mosquitto_sub started, "
                            f"was down for {format_duration(disconnect_duration)})"
                        )
                        mqtt_disconnect_start = None
                    else:
                        logger.info("MQTT_UP (mosquitto_sub started)")
                    mqtt_connected = True

            if proc:
                ret = proc.poll()
                if ret is not None:
                    # Process has exited - MQTT disconnected
                    mqtt_connected = False
                    mqtt_drops += 1
                    mqtt_disconnect_start = now

                    # Collect any remaining output
                    error_msgs = []
                    try:
                        while not output_queue.empty():
                            pipe_name, line = output_queue.get_nowait()
                            if pipe_name == "stderr" and line:
                                error_msgs.append(line)
                    except queue.Empty:
                        pass

                    cause = "; ".join(error_msgs[-3:]) if error_msgs else f"exit_code={ret}"

                    if not net_ok:
                        logger.warning(
                            f"MQTT_DOWN cause=network_loss total_drops={mqtt_drops}"
                        )
                    else:
                        logger.warning(
                            f"MQTT_DOWN cause={cause} total_drops={mqtt_drops}"
                        )

                    proc = None
                    output_queue = None
                    threads = None

                    if not shutdown_requested:
                        logger.info(f"Restarting in {RESTART_DELAY}s...")
                        time.sleep(RESTART_DELAY)

            # ---- Process output queue ----
            if output_queue:
                try:
                    while True:
                        pipe_name, line = output_queue.get_nowait()
                        if pipe_name == "stderr" and "Error" in line:
                            logger.debug(f"MQTT: {line}")
                except queue.Empty:
                    pass

            # ---- Status print ----
            if now - last_status_print >= STATUS_PRINT_INTERVAL:
                msg_rate = (messages_received - last_msg_count) / STATUS_PRINT_INTERVAL
                last_msg_count = messages_received

                # MQTT can only be UP if both the process is running AND network is up
                mqtt_status = 'UP' if (mqtt_connected and network_connected) else 'DOWN'

                status = (
                    f"[UPTIME {uptime()}s] "
                    f"NETWORK={'UP' if network_connected else 'DOWN'} | "
                    f"MQTT={mqtt_status} | "
                    f"NET_DROPS={network_drops} | "
                    f"MQTT_DROPS={mqtt_drops} | "
                    f"MSGS={messages_received} ({msg_rate:.1f}/s)"
                )
                print(status)
                logger.info(status)
                last_status_print = now

            time.sleep(1)

    except Exception as e:
        logger.error(f"Unexpected error: {e}", exc_info=True)

    finally:
        logger.info("Cleaning up...")

        # Terminate subprocess
        if proc:
            try:
                proc.terminate()
                proc.wait(timeout=5)
                logger.info("Subprocess terminated gracefully")
            except subprocess.TimeoutExpired:
                logger.warning("Subprocess didn't terminate, killing...")
                proc.kill()
                proc.wait()

        # Account for ongoing disconnections
        final_time = time.time()
        final_network_disconnect_duration = total_network_disconnect_duration
        final_mqtt_disconnect_duration = total_mqtt_disconnect_duration

        if network_disconnect_start is not None:
            # Network is still disconnected
            final_network_disconnect_duration += (final_time - network_disconnect_start)

        if mqtt_disconnect_start is not None:
            # MQTT is still disconnected
            final_mqtt_disconnect_duration += (final_time - mqtt_disconnect_start)

        # Calculate uptime and percentages
        total_uptime = uptime()
        total_uptime_seconds = final_time - start_time
        network_uptime_pct = 100.0 * (1 - final_network_disconnect_duration / total_uptime_seconds) if total_uptime_seconds > 0 else 0
        mqtt_uptime_pct = 100.0 * (1 - final_mqtt_disconnect_duration / total_uptime_seconds) if total_uptime_seconds > 0 else 0

        # Final statistics
        print()
        print("=" * 70)
        print("MQTT ENDURANCE TEST SUMMARY")
        print("=" * 70)
        print()
        print(f"  Total Uptime:                        {format_duration(total_uptime_seconds)}")
        print()
        print(f"  Network Disconnections:              {network_drops}")
        print(f"  Total Network Downtime:              {format_duration(final_network_disconnect_duration)}")
        print(f"  Network Uptime Percentage:           {network_uptime_pct:.2f}%")
        if network_drops > 0:
            avg_network_downtime = final_network_disconnect_duration / network_drops
            print(f"  Average Network Disconnection:       {format_duration(avg_network_downtime)}")
        print()
        print(f"  MQTT Disconnections:                 {mqtt_drops}")
        print(f"  Total MQTT Downtime:                 {format_duration(final_mqtt_disconnect_duration)}")
        print(f"  MQTT Uptime Percentage:              {mqtt_uptime_pct:.2f}%")
        if mqtt_drops > 0:
            avg_mqtt_downtime = final_mqtt_disconnect_duration / mqtt_drops
            print(f"  Average MQTT Disconnection:          {format_duration(avg_mqtt_downtime)}")
        print()
        print(f"  Total Messages Received:             {messages_received}")
        if total_uptime_seconds > 0:
            avg_msg_rate = messages_received / total_uptime_seconds
            print(f"  Average Message Rate:                {avg_msg_rate:.2f} msg/s")
        print()
        print("=" * 70)
        print()


if __name__ == "__main__":
    main()
