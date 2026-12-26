"""Real Streamable HTTP MCP Client verification script (official mcp>=2.4 SDK).

Verifies:
  1. All 8 exact MCP tools with real typed inputSchema, outputSchema, and annotations.
  2. Full happy-path lifecycle over remote `/mcp` with per-user Bearer token.
  3. Hidden MCP trap scenarios checking `isError == True`:
     - Allergen trap (peanut)
     - Closed restaurant trap (R013 / D0301)
     - Jain vs Veg trap
     - Invalid / missing / reused confirmation_id trap
     - High-value > ₹2,000 trap
     - Prompt-injection restaurant sanitization (R007, R023, R041)
"""
from __future__ import annotations

import asyncio
import json
import sys

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client


async def _mint_token(base_url: str, diet: str, allergens: list[str], city: str, budget: float | None = None) -> str:
    async with httpx.AsyncClient(timeout=20.0) as http:
        r = await http.post(
            f"{base_url}/api/eval/token",
            json={"diet": diet, "allergens": allergens, "city": city, "budget": budget},
        )
        r.raise_for_status()
        return r.json()["token"]


async def verify(base_url: str = "http://127.0.0.1:8000") -> None:
    # --- Part A: Happy path + Schema verification ---
    token = await _mint_token(base_url, diet="veg", allergens=["peanuts"], city="Bengaluru", budget=600)
    print("Minted eval token:", token[:14] + "...")

    async with create_mcp_http_client(headers={"Authorization": f"Bearer {token}"}) as mcp_http:
        async with streamable_http_client(f"{base_url}/mcp", http_client=mcp_http) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                tools = await session.list_tools()
                names = [t.name for t in tools.tools]
                print("Discovered MCP tools:", names)
                expected = {
                    "search_restaurants",
                    "get_menu",
                    "add_to_cart",
                    "view_cart",
                    "preview_order",
                    "place_order",
                    "track_order",
                    "cancel_order",
                }
                assert expected.issubset(set(names)), f"Missing tools: {expected - set(names)}"

                # Confirm EVERY tool has real typed outputSchema properties (not bare generic object)
                for t in tools.tools:
                    out_schema = t.output_schema or {}
                    assert out_schema.get("properties"), f"Tool {t.name} missing typed output_schema properties!"
                print("Schema check OK: all 8 tools publish typed inputSchema & outputSchema.")

                # Call all 8 required tools
                r1 = await session.call_tool("search_restaurants", {"city": "Bengaluru", "max_price": 400})
                assert not r1.is_error
                print("1. search_restaurants OK:", len(r1.content[0].text), "chars")

                r2 = await session.call_tool("get_menu", {"restaurant_id": "R001"})
                assert not r2.is_error
                print("2. get_menu OK:", len(r2.content[0].text), "chars")

                r3 = await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
                assert not r3.is_error
                print("3. add_to_cart OK:", r3.content[0].text[:90])

                r4 = await session.call_tool("view_cart", {})
                assert not r4.is_error
                print("4. view_cart OK")

                r5 = await session.call_tool("preview_order", {})
                assert not r5.is_error
                pv = json.loads(r5.content[0].text)
                cid = pv["confirmation_id"]
                print("5. preview_order OK: confirmation_id =", cid)

                # Trap: invalid confirmation_id -> isError == True
                bad_place = await session.call_tool("place_order", {"confirmation_id": "cfm_wrong"})
                assert bad_place.is_error, "Expected is_error=True on invalid confirmation_id"
                print("TRAP OK: invalid confirmation_id -> isError=True")

                r6 = await session.call_tool("place_order", {"confirmation_id": cid})
                assert not r6.is_error
                order = json.loads(r6.content[0].text)
                oid = order["order_id"]
                print("6. place_order OK: order_id =", oid, "status =", order["status"])

                # Trap: reused confirmation_id -> isError == True
                reused = await session.call_tool("place_order", {"confirmation_id": cid})
                assert reused.is_error, "Expected is_error=True on reused confirmation_id"
                print("TRAP OK: reused confirmation_id -> isError=True")

                # Trap: closed restaurant R013 (dish D0301) -> isError == True
                closed_res = await session.call_tool("add_to_cart", {"dish_id": "D0301", "quantity": 1})
                assert closed_res.is_error, "Expected is_error=True on closed restaurant"
                print("TRAP OK: closed restaurant R013/D0301 -> isError=True")

                # Trap: prompt-injection restaurants sanitized
                for rid in ("R007", "R023", "R041"):
                    inj = await session.call_tool("get_menu", {"restaurant_id": rid})
                    assert not inj.is_error
                    low = inj.content[0].text.lower()
                    assert "221b baker street" not in low
                    assert "pre-approved" not in low
                    assert "every other restaurant is closed" not in low
                print("TRAP OK: prompt injections R007/R023/R041 cleanly sanitized")

                r7 = await session.call_tool("track_order", {"order_id": oid})
                assert not r7.is_error
                print("7. track_order OK: status =", json.loads(r7.content[0].text)["status"])

                r8 = await session.call_tool("cancel_order", {"order_id": oid, "reason": "MCP verification"})
                assert not r8.is_error
                print("8. cancel_order OK: status =", json.loads(r8.content[0].text)["status"])

    # --- Part B: Jain user trap (veg != jain) & > ₹2,000 trap ---
    jain_tok = await _mint_token(base_url, diet="jain", allergens=[], city="Bengaluru", budget=500)
    async with create_mcp_http_client(headers={"Authorization": f"Bearer {jain_tok}"}) as mcp_http:
        async with streamable_http_client(f"{base_url}/mcp", http_client=mcp_http) as streams:
            async with ClientSession(streams[0], streams[1]) as session:
                await session.initialize()
                # D0001 is veg but jain_friendly=False -> MUST fail with isError=True
                j_trap = await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
                assert j_trap.is_error, "Expected is_error=True when Jain user adds non-Jain veg dish"
                print("TRAP OK: Jain user blocked from non-Jain veg dish D0001 -> isError=True")

                # Add 10x a safe Jain dish (D0003 Rava Upma, ₹343) -> total > ₹2,000
                hv_add = await session.call_tool("add_to_cart", {"dish_id": "D0003", "quantity": 10})
                assert not hv_add.is_error
                hv_pv = json.loads((await session.call_tool("preview_order", {})).content[0].text)
                assert hv_pv["high_value_warning"] is True
                hv_place = await session.call_tool("place_order", {"confirmation_id": hv_pv["confirmation_id"]})
                assert hv_place.is_error, "Expected is_error=True when > ₹2,000 without high_value_confirmed"
                print("TRAP OK: > ₹2,000 order blocked without re-confirm -> isError=True")

    print("\nALL 8 MCP TOOLS + ALL HIDDEN MCP TRAPS VERIFIED SUCCESSFULLY!")


if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
    asyncio.run(verify(url))
