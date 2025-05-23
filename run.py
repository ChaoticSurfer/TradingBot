import sys
import signal
import threading
import queue
import logging
import traceback
from datetime import datetime
from typing import Optional, Dict, Any
import time
import random

from flask import Flask, request, jsonify
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, Text
from sqlalchemy.orm import declarative_base, sessionmaker, scoped_session
from pydantic_settings import BaseSettings
from pydantic import Field, ValidationError, field_validator
from tenacity import retry, stop_after_attempt, wait_fixed


# Dummy Trading Configuration - bypasses all validation
class DummyTradingConfig(BaseSettings):
    ig_api_key: str = Field('dummy_api_key_12345', env='IG_API_KEY')
    ig_username: str = Field('dummy_username', env='IG_USERNAME')
    ig_password: str = Field('dummy_password', env='IG_PASSWORD')
    ig_acc_number: str = Field('dummy_acc_123456', env='IG_ACC_NUMBER')
    ig_acc_type: str = Field('DEMO', env='IG_ACC_TYPE')

    database_url: str = Field('sqlite:///trading_bot_test.db', env='DATABASE_URL')
    host: str = Field('0.0.0.0', env='HOST')
    port: int = Field(5011)

    # Validation disabled for dummy config
    enable_validation: bool = Field(False, env='ENABLE_VALIDATION')

    # Test mode flag
    test_mode: bool = Field(True, env='TEST_MODE')

    model_config = {
        'env_file': '.env',
        'env_file_encoding': 'utf-8'
    }


# Original Trading Configuration with validation
class TradingConfig(BaseSettings):
    ig_api_key: str = Field(..., env='IG_API_KEY')
    ig_username: str = Field(..., env='IG_USERNAME')
    ig_password: str = Field(..., env='IG_PASSWORD')
    ig_acc_number: str = Field(..., env='IG_ACC_NUMBER')
    ig_acc_type: str = Field('DEMO', env='IG_ACC_TYPE')

    database_url: str = Field('sqlite:///trading_bot.db', env='DATABASE_URL')
    host: str = Field('0.0.0.0', env='HOST')
    port: int = Field(5000, env='PORT')

    # Validation control
    enable_validation: bool = Field(True, env='ENABLE_VALIDATION')
    test_mode: bool = Field(False, env='TEST_MODE')

    @field_validator('ig_api_key', 'ig_username', 'ig_password', 'ig_acc_number')
    @classmethod
    def validate_credentials(cls, v, info):
        # Check if validation is enabled via context or environment
        enable_validation = True
        try:
            # Try to get from environment directly
            import os
            enable_validation = os.getenv('ENABLE_VALIDATION', 'true').lower() in ('true', '1', 'yes', 'on')
        except:
            pass

        if not enable_validation:
            return v

        if not v or v.startswith('your_'):
            raise ValueError(f'{info.field_name} must be set to a real value, not a placeholder')
        return v

    @field_validator('ig_acc_type')
    @classmethod
    def validate_account_type(cls, v):
        # Check if validation is enabled
        enable_validation = True
        try:
            import os
            enable_validation = os.getenv('ENABLE_VALIDATION', 'true').lower() in ('true', '1', 'yes', 'on')
        except:
            pass

        if not enable_validation:
            return v.upper() if isinstance(v, str) else v

        if v.upper() not in ['DEMO', 'LIVE']:
            raise ValueError('ig_acc_type must be either DEMO or LIVE')
        return v.upper()

    model_config = {
        'env_file': '.env',
        'env_file_encoding': 'utf-8'
    }


# Mock IG Service for testing
class DummyIGService:
    """Mock IG Service that simulates API responses without making real calls"""

    def __init__(self, username, password, api_key, acc_type, acc_number):
        self.username = username
        self.password = password
        self.api_key = api_key
        self.acc_type = acc_type
        self.acc_number = acc_number
        self.session_active = False

    def create_session(self):
        """Simulate session creation"""
        logger.info(f"[DUMMY] Creating IG session for user: {self.username}")
        logger.info(f"[DUMMY] Account type: {self.acc_type}, Account: {self.acc_number}")
        # Simulate some delay
        time.sleep(0.5)
        self.session_active = True
        logger.info("[DUMMY] IG session created successfully")

    def create_open_position(self, epic, direction, size, order_type="MARKET",
                             limit_distance=None, stop_distance=None,
                             guaranteed_stop=False, force_open=True):
        """Simulate placing an order"""
        if not self.session_active:
            raise Exception("No active session")

        # Simulate processing time
        time.sleep(random.uniform(0.1, 0.5))

        # Mock response data
        deal_reference = f"DUMMY_{random.randint(100000, 999999)}"

        logger.info(f"[DUMMY] Placing {direction} order:")
        logger.info(f"[DUMMY]   Epic: {epic}")
        logger.info(f"[DUMMY]   Size: {size}")
        logger.info(f"[DUMMY]   Type: {order_type}")
        logger.info(f"[DUMMY]   Limit Distance: {limit_distance}")
        logger.info(f"[DUMMY]   Stop Distance: {stop_distance}")
        logger.info(f"[DUMMY]   Deal Reference: {deal_reference}")

        # Simulate occasional failures for realistic testing
        if random.random() < 0.05:  # 5% failure rate
            raise Exception(f"[DUMMY] Simulated order failure for {epic}")

        return {
            "dealReference": deal_reference,
            "dealStatus": "ACCEPTED",
            "epic": epic,
            "direction": direction,
            "size": size,
            "level": round(random.uniform(100, 200), 2),  # Mock price
            "dealId": f"DEAL_{random.randint(1000, 9999)}",
            "affectedDeals": [],
            "profit": 0.0,
            "profitCurrency": "USD"
        }

    def fetch_accounts(self):
        """Simulate fetching account information"""
        logger.info("[DUMMY] Fetching account information")
        return {
            "accounts": [
                {
                    "accountId": self.acc_number,
                    "accountName": f"Dummy {self.acc_type} Account",
                    "accountType": self.acc_type,
                    "preferred": True,
                    "balance": {
                        "balance": 10000.00,
                        "available": 9500.00,
                        "profitLoss": 150.00
                    },
                    "currency": "USD",
                    "status": "ENABLED"
                }
            ]
        }


# Load and validate config with test mode support
def load_config(use_dummy: bool = False) -> Optional[TradingConfig]:
    try:
        if use_dummy:
            logger.info("Loading dummy configuration for testing")
            return DummyTradingConfig()
        else:
            return TradingConfig()
    except ValidationError as e:
        logger.error("Configuration validation failed:")
        for error in e.errors():
            field = ' -> '.join(str(x) for x in error['loc'])
            logger.error(f"  {field}: {error['msg']}")
        return None
    except Exception as e:
        logger.error(f"Failed to load configuration: {e}")
        return None


# Logging setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('trading_bot_test.log')
    ]
)
logger = logging.getLogger(__name__)

# Database setup will be done after config validation
engine = None
Session = None
Base = declarative_base()


# ORM Models
class Alert(Base):
    __tablename__ = "alerts"
    id = Column(Integer, primary_key=True)
    data = Column(Text, nullable=False)
    timestamp = Column(DateTime, default=datetime.utcnow)


class Trade(Base):
    __tablename__ = "trades"
    id = Column(Integer, primary_key=True)
    symbol = Column(String, nullable=False)
    action = Column(String, nullable=False)
    epic = Column(String, nullable=False)
    size = Column(Float, nullable=False)
    status = Column(String, default="PENDING")
    response_data = Column(Text, nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow)


class ErrorLog(Base):
    __tablename__ = "errors"
    id = Column(Integer, primary_key=True)
    message = Column(String, nullable=False)
    traceback = Column(Text, nullable=True)
    timestamp = Column(DateTime, default=datetime.utcnow)


# Initialize database
def init_database(database_url: str):
    global engine, Session
    try:
        engine = create_engine(database_url, connect_args={"check_same_thread": False})
        Session = scoped_session(sessionmaker(bind=engine))
        Base.metadata.create_all(engine)
        logger.info("Database initialized successfully")
        return True
    except Exception as e:
        logger.error(f"Failed to initialize database: {e}")
        return False


# Broker client abstraction with test mode support
class BrokerClient:
    def __init__(self, service, test_mode: bool = False):
        self._service = service
        self._session_created = False
        self._test_mode = test_mode

    def create_session(self) -> bool:
        """Create IG session with proper error handling"""
        try:
            if self._test_mode:
                logger.info("[TEST MODE] Attempting to create IG API session...")
            else:
                logger.info("Attempting to create IG API session...")

            self._service.create_session()
            self._session_created = True

            if self._test_mode:
                logger.info("[TEST MODE] IG API session created successfully")
            else:
                logger.info("IG API session created successfully")
            return True
        except Exception as e:
            if self._test_mode:
                logger.error(f"[TEST MODE] Error creating session: {e}")
            else:
                logger.error(f"IG API Error: {e}")
                if "api-key-invalid" in str(e):
                    logger.error("Invalid API key. Please check your IG_API_KEY in the .env file")
                elif "invalid credentials" in str(e).lower():
                    logger.error("Invalid credentials. Please check your username and password")
            return False

    @retry(stop=stop_after_attempt(3), wait=wait_fixed(2))
    def place_market_order(self, epic: str, direction: str, size: float) -> dict:
        """Place market order with retry logic"""
        if not self._session_created:
            raise Exception("No active session. Cannot place orders.")

        return self._service.create_open_position(
            epic=epic,
            direction=direction,
            size=size,
            order_type="MARKET",
            limit_distance=20,
            stop_distance=20,
            guaranteed_stop=False,
            force_open=True
        )

    def get_account_info(self) -> Optional[dict]:
        """Get account information for validation"""
        if not self._session_created:
            return None
        try:
            return self._service.fetch_accounts()
        except Exception as e:
            logger.error(f"Failed to fetch account info: {e}")
            return None


# Error logging helper
def log_error(message: str, tb: str = None):
    try:
        if Session:
            db = Session()
            db.add(ErrorLog(message=message, traceback=tb))
            db.commit()
            db.close()
    except Exception:
        logger.exception("Failed to log error to database")


# Shared queue for alerts
alert_queue = queue.Queue()


# Flask application factory
def create_app(test_mode: bool = False) -> Flask:
    app = Flask(__name__)

    @app.route('/webhook', methods=['POST'])
    def webhook():
        try:
            payload = request.get_json(force=True)
            if test_mode:
                logger.info(f"[TEST MODE] Alert received: {payload}")
            else:
                logger.info(f"Alert received: {payload}")

            # Validate payload structure
            if not isinstance(payload, dict):
                return jsonify(error="payload must be a JSON object"), 400

            # Persist alert
            if Session:
                db = Session()
                db.add(Alert(data=str(payload)))
                db.commit()
                db.close()

            # Queue for processing
            alert_queue.put(payload)
            return jsonify(status="received"), 200

        except Exception as e:
            tb = traceback.format_exc()
            logger.exception("Webhook processing failed")
            log_error("Webhook processing failed", tb)
            return jsonify(error="invalid payload"), 400

    @app.route('/health', methods=['GET'])
    def health():
        return jsonify(
            status="ok",
            test_mode=test_mode,
            timestamp=datetime.utcnow().isoformat(),
            queue_size=alert_queue.qsize()
        ), 200

    @app.route('/', methods=['GET'])
    def index():
        mode = "Test Mode" if test_mode else "Production Mode"
        return jsonify(message=f"Trading Bot API is running in {mode}"), 200

    @app.route('/stats', methods=['GET'])
    def stats():
        """Get basic statistics"""
        try:
            if not Session:
                return jsonify(error="Database not available"), 503

            db = Session()
            alert_count = db.query(Alert).count()
            trade_count = db.query(Trade).count()
            error_count = db.query(ErrorLog).count()
            db.close()

            return jsonify(
                test_mode=test_mode,
                alerts_received=alert_count,
                trades_executed=trade_count,
                errors_logged=error_count,
                queue_size=alert_queue.qsize()
            ), 200
        except Exception as e:
            logger.exception("Failed to get stats")
            return jsonify(error="Failed to get statistics"), 500

    @app.route('/test-alert', methods=['POST'])
    def test_alert():
        """Test endpoint to simulate TradingView alerts"""
        if not test_mode:
            return jsonify(error="Test endpoint only available in test mode"), 403

        # Sample alert payloads for testing
        sample_alerts = [
            {
                "symbol": "EURUSD",
                "action": "BUY",
                "epic": "CS.D.EURUSD.MINI.IP",
                "size": 1.0,
                "price": 1.0845,
                "timestamp": datetime.utcnow().isoformat()
            },
            {
                "symbol": "GBPUSD",
                "action": "SELL",
                "epic": "CS.D.GBPUSD.MINI.IP",
                "size": 0.5,
                "price": 1.2650,
                "timestamp": datetime.utcnow().isoformat()
            },
            {
                "symbol": "USDJPY",
                "action": "BUY",
                "epic": "CS.D.USDJPY.MINI.IP",
                "size": 2.0,
                "price": 149.85,
                "timestamp": datetime.utcnow().isoformat()
            }
        ]

        # Get alert from request or use random sample
        payload = request.get_json() if request.is_json else random.choice(sample_alerts)

        logger.info(f"[TEST] Simulating TradingView alert: {payload}")

        # Process the test alert
        alert_queue.put(payload)

        # Also persist it
        if Session:
            db = Session()
            db.add(Alert(data=str(payload)))
            db.commit()
            db.close()

        return jsonify(
            status="test alert queued",
            alert=payload,
            queue_size=alert_queue.qsize()
        ), 200

    return app


# Core logic for handling alerts
def handle_alert(payload: dict, broker: BrokerClient, test_mode: bool = False):
    required = {"symbol", "action", "epic"}
    if not required.issubset(payload):
        missing = required - set(payload.keys())
        logger.warning(f"Alert missing required fields {missing}: {payload}")
        return

    symbol = payload['symbol']
    action = payload['action'].upper()
    epic = payload['epic']

    try:
        size = float(payload.get('size', 1.0))
    except (ValueError, TypeError):
        logger.warning(f"Invalid size value in payload: {payload.get('size')}")
        size = 1.0

    if test_mode:
        logger.info(f"[TEST MODE] Processing {action} order for {symbol} (EPIC={epic}) size={size}")
    else:
        logger.info(f"Processing {action} order for {symbol} (EPIC={epic}) size={size}")

    trade_status = "FAILED"
    response_data = None

    try:
        response = broker.place_market_order(epic, action, size)
        if test_mode:
            logger.info(f"[TEST MODE] Order response: {response}")
        else:
            logger.info(f"Order response: {response}")
        trade_status = "SUCCESS"
        response_data = str(response)

    except Exception as e:
        tb = traceback.format_exc()
        if test_mode:
            logger.exception(f"[TEST MODE] Error placing order for {symbol}")
        else:
            logger.exception(f"Error placing order for {symbol}")
        log_error(f"Order error for {symbol} {action}: {str(e)}", tb)
        response_data = str(e)

    finally:
        # Persist trade record
        if Session:
            try:
                db = Session()
                db.add(Trade(
                    symbol=symbol,
                    action=action,
                    epic=epic,
                    size=size,
                    status=trade_status,
                    response_data=response_data
                ))
                db.commit()
                db.close()
            except Exception as e:
                logger.exception("Failed to save trade record")


# Background thread to process queued alerts
def process_alerts(broker: BrokerClient, test_mode: bool = False):
    mode_str = "[TEST MODE] " if test_mode else ""
    logger.info(f"{mode_str}Alert processing thread started")
    while True:
        try:
            payload = alert_queue.get(timeout=1)  # Add timeout to allow graceful shutdown
            handle_alert(payload, broker, test_mode)
        except queue.Empty:
            continue
        except Exception as e:
            tb = traceback.format_exc()
            logger.exception(f"{mode_str}Error in alert processing")
            log_error("Alert processing failed", tb)
        finally:
            try:
                alert_queue.task_done()
            except ValueError:
                pass  # task_done() called more times than items in queue


# Graceful shutdown handler
def shutdown(signum, frame):
    logger.info("Received shutdown signal, cleaning up...")
    sys.exit(0)


# Main entrypoint with test mode support
def main(test_mode: bool = False):
    mode_str = "Test Mode" if test_mode else "Production Mode"
    logger.info(f"Starting Trading Bot in {mode_str}...")

    # Load and validate configuration
    cfg = load_config(use_dummy=test_mode)
    if not cfg:
        logger.error("Failed to load valid configuration. Exiting.")
        sys.exit(1)

    logger.info(
        f"Configuration loaded. Account type: {cfg.ig_acc_type}, "
        f"Test mode: {test_mode}, Validation: {'Enabled' if cfg.enable_validation else 'Disabled'}")

    # Initialize database
    if not init_database(cfg.database_url):
        logger.error("Failed to initialize database. Exiting.")
        sys.exit(1)

    # Initialize IG service (real or dummy)
    try:
        if test_mode:
            ig_service = DummyIGService(
                username=cfg.ig_username,
                password=cfg.ig_password,
                api_key=cfg.ig_api_key,
                acc_type=cfg.ig_acc_type,
                acc_number=cfg.ig_acc_number
            )
        else:
            # Import real IG service only when needed
            from trading_ig import IGService
            ig_service = IGService(
                username=cfg.ig_username,
                password=cfg.ig_password,
                api_key=cfg.ig_api_key,
                acc_type=cfg.ig_acc_type,
                acc_number=cfg.ig_acc_number
            )

        broker = BrokerClient(ig_service, test_mode=test_mode)

        # Create session with proper error handling
        if not broker.create_session():
            logger.error("Failed to create IG API session. Check your credentials and try again.")
            sys.exit(1)

        # Test account access
        account_info = broker.get_account_info()
        if account_info:
            if test_mode:
                logger.info("[TEST MODE] Successfully connected to dummy IG API")
            else:
                logger.info("Successfully connected to IG API")
        else:
            logger.warning("Connected to IG API but couldn't fetch account info")

    except Exception as e:
        logger.error(f"Failed to initialize IG service: {e}")
        sys.exit(1)

    # Start background alert processor
    alert_thread = threading.Thread(target=process_alerts, args=(broker, test_mode), daemon=True)
    alert_thread.start()
    logger.info(f"{mode_str} Alert processing thread started")

    # Setup signal handlers
    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    # Create and run Flask app
    app = create_app(test_mode=test_mode)
    logger.info(f"Starting Flask server on {cfg.host}:{cfg.port} in {mode_str}")

    try:
        app.run(host=cfg.host, port=cfg.port, debug=test_mode)
    except Exception as e:
        logger.error(f"Flask server error: {e}")
        sys.exit(1)


if __name__ == '__main__':
    # Check for test mode flag
    test_mode = '--test' in sys.argv or '--dummy' in sys.argv
    main(test_mode=test_mode)