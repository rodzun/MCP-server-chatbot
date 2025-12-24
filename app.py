import streamlit as st
import requests
import json
import os
import re
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")
MODEL_NAME = os.getenv("MODEL_NAME", "openai/gpt-4o-mini")

client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=OPENROUTER_API_KEY,
)

class MCPClient:
    def __init__(self, server_url):
        self.server_url = server_url

    def _send_rpc(self, method, params={}, id=1):
        payload = {"jsonrpc": "2.0", "id": id, "method": method, "params": params}
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        try:
            response = requests.post(self.server_url, json=payload, headers=headers, stream=True, timeout=20)
            response.raise_for_status()
            content_type = response.headers.get('Content-Type', '').lower()
            if 'application/json' in content_type:
                return response.json()
            else:
                result = ""
                for line in response.iter_lines():
                    if line:
                        decoded = line.decode('utf-8').strip()
                        if decoded.startswith("data: "):
                            decoded = decoded[6:]
                        result += decoded
                return json.loads(result)
        except Exception as e:
            return {"error": str(e)}

    def discover_tools(self):
        result = self._send_rpc("tools/list", {})
        if "error" in result:
            return {"tools": []}
        return {"tools": result.get("result", {}).get("tools", [])}

    def call_tool(self, tool_name, arguments):
        result = self._send_rpc("tools/call", {"name": tool_name, "arguments": arguments})
        if "error" in result:
            return f"Error: {result['error']}"
        content = result.get("result", {}).get("content", [])
        output = "\n".join([item.get("text", "") for item in content if item.get("text")])
        return output or "No content returned."

MCP_SERVER_URL = "https://vipfapwm3x.us-east-1.awsapprunner.com/mcp"
mcp_client = MCPClient(MCP_SERVER_URL)
tools = mcp_client.discover_tools().get("tools", [])

def parse_customer_id(result):
    match = re.search(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', result, re.IGNORECASE)
    if match:
        return match.group(0)
    return None

def generate_response(query, history):
    history_str = "\n".join([f"{m['role'].capitalize()}: {m['content']}" for m in history])
    tools_list = json.dumps(tools, indent=2)
    customer_id = st.session_state.customer_data.get('id', 'None')

    system_prompt = f"You are a friendly customer support chatbot.\nLogged in customer ID: {customer_id}\nAvailable tools: {tools_list}"

    user_prompt = f"Chat history:\n{history_str}\n\nUser: {query}\n\nIf you need a tool, output [TOOL: tool_name arguments]. Else respond naturally."

    try:
        completion = client.chat.completions.create(
            model=MODEL_NAME,
            messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": user_prompt}],
            max_tokens=300,
            temperature=0.4,
            timeout=20
        )
        response = completion.choices[0].message.content.strip()
        print("LLM decision:", response)
    except Exception as e:
        print("LLM error:", e)
        return "Lo siento, problema técnico. Intenta de nuevo."

    if response.startswith("[TOOL:"):
        try:
            tool_part = response.split("[TOOL:")[1].split("]")[0].strip()
            tool_name, args_str = tool_part.split(" ", 1)
            args = json.loads(args_str)
            print(f"Calling {tool_name} with {args}")

            mcp_result = mcp_client.call_tool(tool_name, args)
            print("MCP result:\n", mcp_result)

            cid = parse_customer_id(mcp_result)
            if cid:
                st.session_state.customer_data["id"] = cid

            # RESPUESTA DIRECTA SIN SEGUNDA LLAMADA AL LLM
            if "verified" in mcp_result.lower():
                return "¡Cuenta verificada correctamente! 😊\n¿En qué te puedo ayudar hoy? ¿Buscas un monitor o impresora?"
            elif "not found" in mcp_result.lower() or "no products" in mcp_result.lower():
                return "Lo siento, no encontré productos con esa búsqueda.\n¿Quieres probar con otra descripción (ej: 'monitor 27 pulgadas', 'impresora láser')?"
            else:
                return f"Aquí tienes los resultados:\n\n{mcp_result}\n\n¿Te interesa alguno? Puedo darte más detalles o ayudarte a comprarlo. 😊"

        except Exception as e:
            print("Tool error:", e)
            return "Problema al consultar el inventario. Intenta con otra búsqueda."

    return response

# UI
st.title("Customer Support Chatbot - MCP")

if "messages" not in st.session_state:
    st.session_state.messages = []
if "customer_data" not in st.session_state:
    st.session_state.customer_data = {}

for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])

if prompt := st.chat_input("¿En qué te ayudo?"):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.markdown(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Consultando..."):
            response = generate_response(prompt, st.session_state.messages[:-1])
        st.markdown(response)
    st.session_state.messages.append({"role": "assistant", "content": response})

with st.sidebar:
    st.markdown("**MCP Tools**")
    st.json(tools)
    st.markdown("**Cliente**")
    st.json(st.session_state.customer_data)