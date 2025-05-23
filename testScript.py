#!/usr/bin/env python3
"""
TradingView Webhook Test Script - Fixed Version

This script simulates TradingView alerts being sent to your trading bot
for testing the integration before connecting real TradingView alerts.

Fixed issues:
- Corrected default port to match dummy config (5011)
- Added better error handling and connection detection
- Auto-detects test mode and adjusts accordingly
- Improved user feedback and error messages
"""

import requests
import json
import time
import random
import sys
from datetime import datetime
from typing import Dict, List

# Sample alert payloads that mimic TradingView format
SAMPLE_ALERTS = [
    {
        "symbol": "EURUSD",
        "action": "BUY",
        "epic": "CS.D.EURUSD.MINI.IP",
        "size": 1.0,
        "price": 1.0850,
        "timestamp": "{{time}}",
        "strategy": "MA_Crossover",
        "timeframe": "1H"
    },
    {
        "symbol": "GBPUSD",
        "action": "SELL",
        "epic": "CS.D.GBPUSD.MINI.IP",
        "size": 0.5,
        "price": 1.2650,
        "timestamp": "{{time}}",
        "strategy": "RSI_Divergence",
        "timeframe": "4H"
    },
    {
        "symbol": "USDJPY",
        "action": "BUY",
        "epic": "CS.D.USDJPY.MINI.IP",
        "size": 2.0,
        "price": 150.25,
        "timestamp": "{{time}}",
        "strategy": "Breakout",
        "timeframe": "15M"
    },
    {
        "symbol": "BTCUSD",
        "action": "SELL",
        "epic": "CS.D.BITCOIN.CFD.IP",
        "size": 0.1,
        "price": 45000.00,
        "timestamp": "{{time}}",
        "strategy": "Support_Resistance",
        "timeframe": "1D"
    },
    {
        "symbol": "XAUUSD",
        "action": "BUY",
        "epic": "CS.D.CFEGOLD.CFD.IP",
        "size": 0.25,
        "price": 2050.00,
        "timestamp": "{{time}}",
        "strategy": "Trend_Following",
        "timeframe": "1H"
    }
]


class WebhookTester:
    def __init__(self, host: str = "localhost", port: int = None):
        # Try common ports if none specified
        self.host = host
        self.possible_ports = [port] if port else [8000]  # 5011 first (test mode default)
        self.base_url = None
        self.is_test_mode = False

        # URLs will be set after connection is established
        self.webhook_url = None
        self.stats_url = None
        self.health_url = None
        self.test_alert_url = None

        # Find working connection
        self._find_working_connection()

    def _find_working_connection(self):
        """Try to find a working connection to the bot"""
        print("🔍 Searching for trading bot...")

        for port in self.possible_ports:
            base_url = f"http://{self.host}:{port}"
            health_url = f"{base_url}/health"

            try:
                print(f"   Trying {base_url}...")
                response = requests.get(health_url, timeout=3)
                if response.status_code == 200:
                    data = response.json()
                    self.base_url = base_url
                    self.is_test_mode = data.get('test_mode', False)

                    # Set all URLs
                    self.webhook_url = f"{base_url}/webhook"
                    self.stats_url = f"{base_url}/stats"
                    self.health_url = health_url
                    self.test_alert_url = f"{base_url}/test-alert"

                    mode = "TEST MODE" if self.is_test_mode else "PRODUCTION MODE"
                    print(f"✅ Found bot at {base_url} running in {mode}")
                    return

            except requests.exceptions.RequestException:
                continue

        print("❌ Could not connect to trading bot!")
        print("   Make sure the bot is running with:")
        print("   - Test mode: python trading_bot.py --test")
        print("   - Production: python trading_bot.py")
        print("   - Expected ports: 5011 (test), 5000 (prod), 8000 (alt)")
        sys.exit(1)

    def check_health(self) -> bool:
        """Check if the trading bot is running"""
        if not self.base_url:
            print("❌ No connection to bot established")
            return False

        try:
            response = requests.get(self.health_url, timeout=5)
            if response.status_code == 200:
                data = response.json()
                mode = "TEST MODE" if data.get('test_mode') else "PRODUCTION MODE"
                print(f"✅ Bot is healthy ({mode}): {data}")
                return True
            else:
                print(f"❌ Health check failed: {response.status_code}")
                return False
        except requests.exceptions.RequestException as e:
            print(f"❌ Cannot connect to bot: {e}")
            return False

    def send_alert(self, payload: Dict) -> bool:
        """Send a single alert to the webhook"""
        if not self.webhook_url:
            print("❌ No webhook URL available")
            return False

        # Replace timestamp placeholder
        if payload.get("timestamp") == "{{time}}":
            payload["timestamp"] = datetime.utcnow().isoformat()

        try:
            mode_prefix = "[TEST] " if self.is_test_mode else ""
            print(
                f"📤 {mode_prefix}Sending alert: {payload['symbol']} {payload['action']} (size: {payload.get('size', 'N/A')})")

            response = requests.post(
                self.webhook_url,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=10
            )

            if response.status_code == 200:
                result = response.json()
                print(f"✅ Alert sent successfully: {result}")
                return True
            else:
                print(f"❌ Alert failed: {response.status_code} - {response.text}")
                return False

        except requests.exceptions.RequestException as e:
            print(f"❌ Error sending alert: {e}")
            return False

    def get_stats(self) -> Dict:
        """Get bot statistics"""
        if not self.stats_url:
            return {}

        try:
            response = requests.get(self.stats_url, timeout=5)
            if response.status_code == 200:
                return response.json()
            else:
                print(f"❌ Stats request failed: {response.status_code}")
                return {}
        except requests.exceptions.RequestException as e:
            print(f"❌ Error getting stats: {e}")
            return {}

    def send_test_alert(self) -> bool:
        """Use the bot's built-in test alert endpoint (only works in test mode)"""
        if not self.is_test_mode:
            print("❌ Test alert endpoint only available in test mode")
            return False

        if not self.test_alert_url:
            print("❌ No test alert URL available")
            return False

        try:
            print("🧪 Using bot's built-in test alert generator...")
            response = requests.post(self.test_alert_url, timeout=10)
            if response.status_code == 200:
                data = response.json()
                print(f"✅ Test alert generated: {data}")
                return True
            else:
                print(f"❌ Test alert failed: {response.status_code} - {response.text}")
                return False
        except requests.exceptions.RequestException as e:
            print(f"❌ Error sending test alert: {e}")
            return False

    def run_single_test(self):
        """Send a single random alert"""
        print(f"\n🧪 Running single alert test...")

        if not self.check_health():
            return

        alert = random.choice(SAMPLE_ALERTS).copy()
        success = self.send_alert(alert)

        # Wait a moment then check stats
        print("⏳ Waiting for processing...")
        time.sleep(2)
        stats = self.get_stats()
        if stats:
            print(f"📊 Current stats: {stats}")

    def run_batch_test(self, count: int = 5, delay: float = 1.0):
        """Send multiple alerts with delays"""
        mode_str = "[TEST MODE] " if self.is_test_mode else ""
        print(f"\n🚀 {mode_str}Running batch test ({count} alerts, {delay}s delay)...")

        if not self.check_health():
            return

        initial_stats = self.get_stats()
        print(f"📊 Initial stats: {initial_stats}")

        success_count = 0
        for i in range(count):
            alert = random.choice(SAMPLE_ALERTS).copy()
            print(f"Alert {i + 1}/{count}:")
            if self.send_alert(alert):
                success_count += 1

            if i < count - 1:  # Don't sleep after last alert
                time.sleep(delay)

        # Wait for processing
        print("⏳ Waiting for alerts to process...")
        time.sleep(3)

        final_stats = self.get_stats()
        print(f"📊 Final stats: {final_stats}")
        print(f"✅ Successfully sent {success_count}/{count} alerts")

    def run_stress_test(self, count: int = 20, delay: float = 0.1):
        """Send many alerts quickly to test performance"""
        mode_str = "[TEST MODE] " if self.is_test_mode else ""
        print(f"\n⚡ {mode_str}Running stress test ({count} alerts, {delay}s delay)...")

        if not self.check_health():
            return

        initial_stats = self.get_stats()
        print(f"📊 Initial stats: {initial_stats}")

        start_time = time.time()
        success_count = 0

        for i in range(count):
            alert = random.choice(SAMPLE_ALERTS).copy()
            print(f"Stress alert {i + 1}/{count}: {alert['symbol']} {alert['action']}")
            if self.send_alert(alert):
                success_count += 1
            time.sleep(delay)

        end_time = time.time()
        duration = end_time - start_time

        # Wait for processing
        print("⏳ Waiting for all alerts to process...")
        time.sleep(5)

        final_stats = self.get_stats()

        print(f"⚡ Stress test completed:")
        print(f"   Duration: {duration:.2f} seconds")
        print(f"   Rate: {count / duration:.2f} alerts/second")
        print(f"   Success: {success_count}/{count} alerts")
        print(f"   📊 Stats change:")
        print(f"      Before: {initial_stats}")
        print(f"      After:  {final_stats}")

    def test_invalid_payloads(self):
        """Test error handling with invalid payloads"""
        print("\n🚨 Testing invalid payloads...")

        invalid_payloads = [
            ({}, "Empty payload"),
            ({"symbol": "TEST"}, "Missing action and epic"),
            ({"symbol": "TEST", "action": "BUY"}, "Missing epic"),
            ({"symbol": "TEST", "action": "INVALID", "epic": "TEST.IP"}, "Invalid action"),
            ({"symbol": "TEST", "action": "BUY", "epic": "TEST.IP", "size": "invalid"}, "Invalid size type"),
            ({"symbol": "", "action": "BUY", "epic": "TEST.IP"}, "Empty symbol"),
        ]

        for i, (payload, description) in enumerate(invalid_payloads):
            print(f"\nTest {i + 1}: {description}")
            print(f"Payload: {payload}")

            try:
                response = requests.post(
                    self.webhook_url,
                    json=payload,
                    headers={"Content-Type": "application/json"},
                    timeout=5
                )
                print(f"   Response: {response.status_code} - {response.text}")
            except Exception as e:
                print(f"   Error: {e}")

        # Test completely invalid JSON
        print(f"\nTest {len(invalid_payloads) + 1}: Invalid JSON")
        try:
            response = requests.post(
                self.webhook_url,
                data="not_valid_json",
                headers={"Content-Type": "application/json"},
                timeout=5
            )
            print(f"   Response: {response.status_code} - {response.text}")
        except Exception as e:
            print(f"   Error: {e}")

    def show_sample_alerts(self):
        """Display available sample alerts"""
        print("\n📋 Available sample alerts:")
        for i, alert in enumerate(SAMPLE_ALERTS, 1):
            print(
                f"{i}. {alert['symbol']} {alert['action']} - Size: {alert['size']} - Strategy: {alert.get('strategy', 'N/A')}")


def main():
    print("🤖 TradingView Webhook Tester - Fixed Version")
    print("=" * 60)

    # Try to connect to bot
    try:
        tester = WebhookTester()
    except SystemExit:
        return

    mode_indicator = " [TEST MODE]" if tester.is_test_mode else " [PRODUCTION]"
    print(f"\n🔗 Connected to bot at {tester.base_url}{mode_indicator}")

    while True:
        print(f"\n{'=' * 50}")
        print("Choose a test:")
        print("1. Health check")
        print("2. Send single random alert")
        print("3. Send batch alerts (5)")
        print("4. Stress test (20 alerts)")
        print("5. Test invalid payloads")
        if tester.is_test_mode:
            print("6. Use built-in test alert (test mode only)")
        print("7. Show current stats")
        print("8. Custom alert")
        print("9. Show sample alerts")
        print("10. Connection info")
        print("0. Exit")

        try:
            choice = input(f"\nEnter choice (0-10): ").strip()

            if choice == "0":
                print("👋 Goodbye!")
                break
            elif choice == "1":
                tester.check_health()
            elif choice == "2":
                tester.run_single_test()
            elif choice == "3":
                tester.run_batch_test(5, 1.0)
            elif choice == "4":
                count = input("Enter number of alerts (default 20): ").strip()
                count = int(count) if count.isdigit() else 20
                tester.run_stress_test(count, 0.1)
            elif choice == "5":
                tester.test_invalid_payloads()
            elif choice == "6":
                if tester.is_test_mode:
                    tester.send_test_alert()
                else:
                    print("❌ Test alert endpoint only available in test mode")
            elif choice == "7":
                stats = tester.get_stats()
                if stats:
                    print(f"📊 Current statistics:")
                    for key, value in stats.items():
                        print(f"   {key}: {value}")
                else:
                    print("❌ Could not retrieve stats")
            elif choice == "8":
                print("\nEnter custom alert (JSON format):")
                print("Required fields: symbol, action, epic")
                print("Optional fields: size, price, timestamp, strategy, timeframe")
                print(
                    "Example: {\"symbol\":\"EURUSD\",\"action\":\"BUY\",\"epic\":\"CS.D.EURUSD.MINI.IP\",\"size\":1.0}")
                try:
                    custom_input = input("JSON: ").strip()
                    if custom_input:
                        custom_alert = json.loads(custom_input)
                        tester.send_alert(custom_alert)
                    else:
                        print("❌ Empty input")
                except json.JSONDecodeError as e:
                    print(f"❌ Invalid JSON: {e}")
                except Exception as e:
                    print(f"❌ Error: {e}")
            elif choice == "9":
                tester.show_sample_alerts()
            elif choice == "10":
                mode = "TEST MODE" if tester.is_test_mode else "PRODUCTION MODE"
                print(f"🔗 Connection Info:")
                print(f"   URL: {tester.base_url}")
                print(f"   Mode: {mode}")
                print(f"   Webhook: {tester.webhook_url}")
                print(f"   Health: {tester.health_url}")
                print(f"   Stats: {tester.stats_url}")
                if tester.is_test_mode:
                    print(f"   Test Alert: {tester.test_alert_url}")
            else:
                print("❌ Invalid choice")

        except KeyboardInterrupt:
            print("\n👋 Goodbye!")
            break
        except Exception as e:
            print(f"❌ Error: {e}")
            import traceback
            traceback.print_exc()


if __name__ == "__main__":
    main()