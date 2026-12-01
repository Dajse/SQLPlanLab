"""
Main Python Bridge - Punto de entrada para comunicación Swift-Python
"""
import sys
import json
from azure_sql_connector import AzureSQLConnector, connect, disconnect, test_connection
from query_validator import validate_syntax, detect_dangerous_operations, format_sql
from cache_manager import store_result, get_result, invalidate_cache
from audit_logger import log_query_execution, get_audit_log
from config_manager import get as config_get, set as config_set, add_project
from error_handler import handle_error


def main():
    """Punto de entrada principal"""
    if len(sys.argv) < 2:
        print("error: No command specified")
        return
    
    command = sys.argv[1]
    args = sys.argv[2:] if len(sys.argv) > 2 else []
    
    try:
        if command == "connect":
            result = connect(args[0], args[1])
            print("success" if result else "error: Connection failed")
        
        elif command == "disconnect":
            disconnect()
            print("success")
        
        elif command == "test_connection":
            result = test_connection(args[0])
            print("success" if result else "error")
        
        elif command == "validate_query":
            result = validate_syntax(args[0])
            print(json.dumps(result))
        
        elif command == "detect_dangerous":
            result = detect_dangerous_operations(args[0])
            print(json.dumps(result))
        
        elif command == "format_sql":
            result = format_sql(args[0])
            print(result)
        
        elif command == "cache_get":
            result = get_result(args[0], args[1], args[2])
            if result:
                print(json.dumps(result))
            else:
                print("error: Not found in cache")
        
        elif command == "config_get":
            result = config_get(args[0])
            print(json.dumps(result) if result else "null")
        
        else:
            print(f"error: Unknown command {command}")
    
    except Exception as e:
        error_response = handle_error(e)
        print(json.dumps(error_response))


if __name__ == "__main__":
    main()
