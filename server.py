#!/usr/bin/env python3
"""
Simple MCP Server for SQL Server with configurable settings
Supports TLS 1.0 for older SQL Server versions
"""

import asyncio
import os
import sys
import pymssql
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

# Read configuration from environment variables
DB_CONFIG = {
    'server': os.getenv('MSSQL_SERVER', 'localhost'),
    'port': int(os.getenv('MSSQL_PORT', '1433')),
    'user': os.getenv('MSSQL_USER', 'sa'),
    'password': os.getenv('MSSQL_PASSWORD', ''),
    'database': os.getenv('MSSQL_DATABASE', 'master'),
    'tds_version': os.getenv('MSSQL_TDS_VERSION', '7.0'),  # 7.0 = SQL Server 2000-2012
    'timeout': int(os.getenv('MSSQL_TIMEOUT', '30')),
    'charset': os.getenv('MSSQL_CHARSET', 'UTF-8'),
    'autocommit': os.getenv('MSSQL_AUTOCOMMIT', 'true').lower() == 'true'
}

# Logging flag
DEBUG = os.getenv('MCP_DEBUG', 'false').lower() == 'true'

def log(message):
    """Log to stderr if debug enabled"""
    if DEBUG:
        print(f"[MCP-DEBUG] {message}", file=sys.stderr, flush=True)

# Create MCP server
app = Server("sqlserver-mcp")

def get_connection():
    """
    Create database connection with TLS 1.0 support
    
    Notes:
    - tds_version 7.0 works with SQL Server 2000-2012
    - pymssql uses FreeTDS which handles TLS 1.0 automatically
    - No explicit SSL/TLS settings needed for older servers
    """
    log(f"Connecting to {DB_CONFIG['server']}:{DB_CONFIG['port']}/{DB_CONFIG['database']}")
    log(f"TDS Version: {DB_CONFIG['tds_version']}")
    
    try:
        conn = pymssql.connect(
            server=DB_CONFIG['server'],
            port=DB_CONFIG['port'],
            user=DB_CONFIG['user'],
            password=DB_CONFIG['password'],
            database=DB_CONFIG['database'],
            tds_version=DB_CONFIG['tds_version'],
            timeout=DB_CONFIG['timeout'],
            charset=DB_CONFIG['charset'],
            autocommit=DB_CONFIG['autocommit']
        )
        log("Connection successful")
        return conn
    except Exception as e:
        log(f"Connection failed: {str(e)}")
        raise

@app.list_tools()
async def list_tools() -> list[Tool]:
    """List available tools"""
    return [
        Tool(
            name="list_tables",
            description="List all tables in the database",
            inputSchema={
                "type": "object",
                "properties": {
                    "schema": {
                        "type": "string",
                        "description": "Filter by schema name (optional)"
                    }
                },
            }
        ),
        Tool(
            name="list_databases",
            description="List all databases on the server",
            inputSchema={
                "type": "object",
                "properties": {},
            }
        ),
        Tool(
            name="describe_table",
            description="Get column information for a specific table",
            inputSchema={
                "type": "object",
                "properties": {
                    "table_name": {
                        "type": "string",
                        "description": "Name of the table (can include schema, e.g., dbo.users)"
                    }
                },
                "required": ["table_name"]
            }
        ),
        Tool(
            name="execute_query",
            description="Execute a SELECT query (read-only, safe mode)",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "SQL SELECT query to execute"
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of rows to return (default: 100)",
                        "default": 100
                    }
                },
                "required": ["query"]
            }
        ),
        Tool(
            name="test_connection",
            description="Test database connection and show server info",
            inputSchema={
                "type": "object",
                "properties": {},
            }
        )
    ]

@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    """Handle tool calls"""
    
    log(f"Tool called: {name} with args: {arguments}")
    
    try:
        if name == "list_tables":
            schema = arguments.get("schema")
            return await list_tables_impl(schema)
        elif name == "list_databases":
            return await list_databases_impl()
        elif name == "describe_table":
            return await describe_table_impl(arguments["table_name"])
        elif name == "execute_query":
            limit = arguments.get("limit", 100)
            return await execute_query_impl(arguments["query"], limit)
        elif name == "test_connection":
            return await test_connection_impl()
        else:
            return [TextContent(type="text", text=f"Unknown tool: {name}")]
    
    except Exception as e:
        error_msg = f"Error executing {name}: {str(e)}"
        log(error_msg)
        return [TextContent(type="text", text=error_msg)]

async def test_connection_impl() -> list[TextContent]:
    """Test connection and get server info"""
    conn = get_connection()
    cursor = conn.cursor()
    
    # Get SQL Server version
    cursor.execute("SELECT @@VERSION")
    version = cursor.fetchone()[0]
    
    # Get current database
    cursor.execute("SELECT DB_NAME()")
    current_db = cursor.fetchone()[0]
    
    # Get server name
    cursor.execute("SELECT @@SERVERNAME")
    server_name = cursor.fetchone()[0]
    
    result = f"""Connection Test Successful!

Server: {server_name}
Current Database: {current_db}
Configuration:
  - Host: {DB_CONFIG['server']}:{DB_CONFIG['port']}
  - User: {DB_CONFIG['user']}
  - Database: {DB_CONFIG['database']}
  - TDS Version: {DB_CONFIG['tds_version']}
  - Timeout: {DB_CONFIG['timeout']}s

SQL Server Version:
{version}
"""
    
    cursor.close()
    conn.close()
    
    return [TextContent(type="text", text=result)]

async def list_databases_impl() -> list[TextContent]:
    """List all databases"""
    conn = get_connection()
    cursor = conn.cursor()
    
    query = """
    SELECT 
        name,
        database_id,
        create_date
    FROM sys.databases
    ORDER BY name
    """
    
    cursor.execute(query)
    rows = cursor.fetchall()
    
    result = f"Databases on server ({len(rows)} total):\n\n"
    for row in rows:
        result += f"  [{row[1]}] {row[0]} (created: {row[2]})\n"
    
    cursor.close()
    conn.close()
    
    return [TextContent(type="text", text=result)]

async def list_tables_impl(schema_filter: str = None) -> list[TextContent]:
    """List all tables"""
    conn = get_connection()
    cursor = conn.cursor()
    
    query = """
    SELECT 
        TABLE_SCHEMA,
        TABLE_NAME,
        TABLE_TYPE
    FROM INFORMATION_SCHEMA.TABLES
    WHERE TABLE_TYPE = 'BASE TABLE'
    """
    
    params = []
    if schema_filter:
        query += " AND TABLE_SCHEMA = %s"
        params.append(schema_filter)
    
    query += " ORDER BY TABLE_SCHEMA, TABLE_NAME"
    
    cursor.execute(query, params if params else None)
    rows = cursor.fetchall()
    
    result = f"Tables in database '{DB_CONFIG['database']}' ({len(rows)} total):\n\n"
    for row in rows:
        result += f"  {row[0]}.{row[1]}\n"
    
    cursor.close()
    conn.close()
    
    return [TextContent(type="text", text=result)]

async def describe_table_impl(table_name: str) -> list[TextContent]:
    """Describe table structure"""
    conn = get_connection()
    cursor = conn.cursor()
    
    # Parse schema and table name
    if '.' in table_name:
        schema, table = table_name.split('.', 1)
    else:
        schema = 'dbo'
        table = table_name
    
    query = """
    SELECT 
        COLUMN_NAME,
        DATA_TYPE,
        CHARACTER_MAXIMUM_LENGTH,
        IS_NULLABLE,
        COLUMN_DEFAULT
    FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s
    ORDER BY ORDINAL_POSITION
    """
    
    cursor.execute(query, (schema, table))
    rows = cursor.fetchall()
    
    if not rows:
        result = f"Table {schema}.{table} not found"
    else:
        result = f"Structure of {schema}.{table}:\n\n"
        result += f"{'Column':<30} {'Type':<20} {'Nullable':<10} {'Default'}\n"
        result += "-" * 80 + "\n"
        
        for row in rows:
            col_name = row[0]
            data_type = row[1]
            max_len = row[2] if row[2] else ''
            nullable = row[3]
            default = row[4] if row[4] else ''
            
            type_str = f"{data_type}({max_len})" if max_len else data_type
            result += f"{col_name:<30} {type_str:<20} {nullable:<10} {default}\n"
    
    cursor.close()
    conn.close()
    
    return [TextContent(type="text", text=result)]

async def execute_query_impl(query: str, limit: int = 100) -> list[TextContent]:
    """Execute SELECT query with safety checks"""
    
    # Security: Only allow SELECT statements
    query_stripped = query.strip()
    query_upper = query_stripped.upper()
    
    if not query_upper.startswith('SELECT'):
        return [TextContent(type="text", text="Error: Only SELECT queries are allowed for safety")]
    
    # Prevent certain dangerous keywords
    dangerous_keywords = ['DROP', 'DELETE', 'INSERT', 'UPDATE', 'TRUNCATE', 'ALTER', 'CREATE', 'EXEC', 'EXECUTE']
    for keyword in dangerous_keywords:
        if keyword in query_upper:
            return [TextContent(type="text", text=f"Error: Keyword '{keyword}' not allowed in queries")]
    
    # Add TOP clause if not present
    if 'TOP' not in query_upper and limit > 0:
        # Insert TOP clause after SELECT
        if query_upper.startswith('SELECT '):
            query_stripped = f"SELECT TOP {limit} " + query_stripped[7:]
    
    conn = get_connection()
    cursor = conn.cursor()
    
    try:
        cursor.execute(query_stripped)
        rows = cursor.fetchall()
        columns = [desc[0] for desc in cursor.description] if cursor.description else []
        
        # Format results
        result = f"Query executed successfully\n"
        result += f"Returned {len(rows)} rows\n\n"
        
        if rows and columns:
            # Calculate column widths
            col_widths = [len(col) for col in columns]
            for row in rows:
                for i, val in enumerate(row):
                    col_widths[i] = max(col_widths[i], len(str(val)))
            
            # Column headers
            header = " | ".join(f"{col:<{col_widths[i]}}" for i, col in enumerate(columns))
            result += header + "\n"
            result += "-" * len(header) + "\n"
            
            # Data rows (limit output to prevent huge responses)
            for row in rows[:500]:  # Max 500 rows in output
                row_str = " | ".join(f"{str(val):<{col_widths[i]}}" for i, val in enumerate(row))
                result += row_str + "\n"
            
            if len(rows) > 500:
                result += f"\n... ({len(rows) - 500} more rows not shown)"
        else:
            result += "No results returned"
        
    except Exception as e:
        result = f"Query execution error: {str(e)}"
        log(result)
    
    cursor.close()
    conn.close()
    
    return [TextContent(type="text", text=result)]

async def main():
    """Run the MCP server"""
    log("Starting MCP Server for SQL Server")
    log(f"Configuration: {DB_CONFIG['server']}:{DB_CONFIG['port']}/{DB_CONFIG['database']}")
    
    async with stdio_server() as (read_stream, write_stream):
        await app.run(
            read_stream,
            write_stream,
            app.create_initialization_options()
        )

if __name__ == "__main__":
    asyncio.run(main())
