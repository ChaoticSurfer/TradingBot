import sys
import signal
import threading
import queue
import logging
import traceback
from datetime import datetime
from typing import Optional, Dict, Any

from flask import Flask, request, jsonify
from sqlalchemy import create_engine, Column, Integer, String, Float, DateTime, Text
from sqlalchemy.orm import declarative_base, sessionmaker, scoped_session
from pydantic_settings import BaseSettings
from pydantic import Field, ValidationError, field_validator
from tenacity import retry, stop_after_attempt, wait_fixed
from trading_ig import IGService
from trading_ig.rest import IGException


# Configuration using Pydantic Settings for validation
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


# Load and validate config
def load_config() -> Optional[TradingConfig]:
    try:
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
        logging.FileHandler('trading_bot.log')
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


# Broker client abstraction
class BrokerClient:
    def __init__(self, service: IGService):
        self._service = service
        self._session_created = False

    def create_session(self) -> bool:
        """Create IG session with proper error handling"""
        try:
            logger.info("Attempting to create IG API session...")
            self._service.create_session()
            self._session_created = True
            logger.info("IG API session created successfully")
            return True
        except IGException as e:
            logger.error(f"IG API Error: {e}")
            if "api-key-invalid" in str(e):
                logger.error("Invalid API key. Please check your IG_API_KEY in the .env file")
            elif "invalid credentials" in str(e).lower():
                logger.error("Invalid credentials. Please check your username and password")
            return False
        except Exception as e:
            logger.error(f"Unexpected error creating session: {e}")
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
def create_app() -> Flask:
    app = Flask(__name__)

    @app.route('/webhook', methods=['POST'])
    def webhook():
        try:
            payload = request.get_json(force=True)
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
            timestamp=datetime.utcnow().isoformat(),
            queue_size=alert_queue.qsize()
        ), 200

    @app.route('/', methods=['GET'])
    def index():
        return jsonify(message="Trading Bot API is running"), 200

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
                alerts_received=alert_count,
                trades_executed=trade_count,
                errors_logged=error_count,
                queue_size=alert_queue.qsize()
            ), 200
        except Exception as e:
            logger.exception("Failed to get stats")
            return jsonify(error="Failed to get statistics"), 500

    return app


# Core logic for handling alerts
def handle_alert(payload: dict, broker: BrokerClient):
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

    logger.info(f"Processing {action} order for {symbol} (EPIC={epic}) size={size}")

    trade_status = "FAILED"
    response_data = None

    try:
        response = broker.place_market_order(epic, action, size)
        logger.info(f"Order response: {response}")
        trade_status = "SUCCESS"
        response_data = str(response)

    except Exception as e:
        tb = traceback.format_exc()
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
def process_alerts(broker: BrokerClient):
    logger.info("Alert processing thread started")
    while True:
        try:
            payload = alert_queue.get(timeout=1)  # Add timeout to allow graceful shutdown
            handle_alert(payload, broker)
        except queue.Empty:
            continue
        except Exception as e:
            tb = traceback.format_exc()
            logger.exception("Error in alert processing")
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


# Main entrypoint
def main():
    logger.info("Starting Trading Bot...")

    # Load and validate configuration
    cfg = load_config()
    if not cfg:
        logger.error("Failed to load valid configuration. Exiting.")
        sys.exit(1)

    logger.info(
        f"Configuration loaded. Account type: {cfg.ig_acc_type}, Validation: {'Enabled' if cfg.enable_validation else 'Disabled'}")

    # Initialize database
    if not init_database(cfg.database_url):
        logger.error("Failed to initialize database. Exiting.")
        sys.exit(1)

    # Initialize IG service
    try:
        ig_service = IGService(
            username=cfg.ig_username,
            password=cfg.ig_password,
            api_key=cfg.ig_api_key,
            acc_type=cfg.ig_acc_type,
            acc_number=cfg.ig_acc_number
        )
        broker = BrokerClient(ig_service)

        # Create session with proper error handling
        if not broker.create_session():
            logger.error("Failed to create IG API session. Check your credentials and try again.")
            sys.exit(1)

        # Test account access
        account_info = broker.get_account_info()
        if account_info:
            logger.info("Successfully connected to IG API")
        else:
            logger.warning("Connected to IG API but couldn't fetch account info")

    except Exception as e:
        logger.error(f"Failed to initialize IG service: {e}")
        sys.exit(1)

    # Start background alert processor
    alert_thread = threading.Thread(target=process_alerts, args=(broker,), daemon=True)
    alert_thread.start()
    logger.info("Alert processing thread started")

    # Setup signal handlers
    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    # Create and run Flask app
    app = create_app()
    logger.info(f"Starting Flask server on {cfg.host}:{cfg.port}")

    try:
        app.run(host=cfg.host, port=cfg.port, debug=False)
    except Exception as e:
        logger.error(f"Flask server error: {e}")
        sys.exit(1)


# Expose for testing
__all__ = ["create_app", "handle_alert", "BrokerClient", "Alert", "Trade", "ErrorLog", "TradingConfig"]

if __name__ == '__main__':
    main()