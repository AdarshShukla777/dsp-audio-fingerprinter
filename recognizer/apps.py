# from django.apps import AppConfig


# class RecognizerConfig(AppConfig):
#     default_auto_field = 'django.db.models.BigAutoField'
#     name = 'recognizer'

from django.apps import AppConfig

class RecognizerConfig(AppConfig):
    name = 'recognizer'
    
    def ready(self):
        """
        Method called when Django starts.
        Initialize database connections and indices here.
        """
        # Import here to avoid circular imports
        from .database import init_elasticsearch_connection
        
        # Initialize databases
        result = init_elasticsearch_connection()
        
        # Optional: Log the result
        import logging
        logger = logging.getLogger(__name__)
        if result:
            logger.info("Successfully initialized databases")
        else:
            logger.warning("Failed to initialize databases")