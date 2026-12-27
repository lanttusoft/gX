/**********************************************************************************************
*
*   [gX: src/tools/agent/agent_protocol.h]
*   gX — a game engine
*
*   Copyright (c) 2026 lanttu, opencode
*
*
*   SPDX-License-Identifier: GPL-3.0-or-later
*
*   This file is part of gX.
*   gX is free software: you can redistribute it and/or modify it under the
*   terms of the GNU General Public License as published by the Free Software
*   Foundation, either version 3 of the License, or (at your option) any later
*   version.
*   gX is distributed in the hope that it will be useful, but WITHOUT ANY
*   WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
*   FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
*   details.
*   You should have received a copy of the GNU General Public License along
*   with gX. If not, see <https://www.gnu.org/licenses/>.
*
*
**********************************************************************************************/

#ifndef GX_AGENT_PROTOCOL_H
#define GX_AGENT_PROTOCOL_H

#include "../../common/types.h"

#ifndef GX_LEAN_RELEASE

#define GX_AGENT_PROTOCOL_SCHEMA 1
//[ai: idea=GX-I338] returned when a command needs loaded runtime state.
#define GX_AGENT_DEFER 2
#define GX_AGENT_MAX_COMMANDS 64
#define GX_AGENT_MAX_OUTPUT_BYTES (8u * 1024u * 1024u)
#define GX_AGENT_CHANNEL_MAX_LINE 8192
//[ai: idea=GX-I338] local channel bounds (dev-only).
#define GX_AGENT_LOCAL_MAX_CLIENTS 4
#define GX_AGENT_LOCAL_OUTBOX_BYTES (64u * 1024u)

#ifdef __cplusplus
extern "C" {
#endif

//[ai: idea=GX-I338] Headless agent protocol entry points. Early runs handle
//   offline queries before engine boot; runtime runs execute queued read-only
//   queries after gX_Load. Dev/tooling only: GX_LEAN_RELEASE compiles no body.
gX_I32 gX_Agent_RunEarly(const gX_I8 *query, const gX_I8 *filePath,
    const gX_I8 *outputPath);
gX_I32 gX_Agent_RunRuntime(const gX_I8 *query, const gX_I8 *filePath,
    const gX_I8 *outputPath);
//[ai: idea=GX-I338] capability tier: "observe" (default, read-only) or
//   "author" (typed channel-only actions); returns 0 on success, 1 if unknown.
gX_I32 gX_Agent_SetCapability(const gX_I8 *name);
//[ai: idea=GX-I338] Live stdio JSONL runtime channel (--agent-stdio): reads
//   requests from stdin, writes ready/responses/events to stdout on the main
//   thread at frame boundaries. Start after gX_Load, update per frame, stop
//   before unload.
gX_I32 gX_Agent_ChannelStart(gX_I0);
//[ai: idea=GX-I338] Local-only channel (--agent-socket): POSIX Unix domain
//   stream socket or Windows named pipe. Same protocol as stdio; up to
//   GX_AGENT_LOCAL_MAX_CLIENTS clients, per-client sessions and budgets.
gX_I32 gX_Agent_ChannelStartLocal(const gX_I8 *endpoint);
gX_I0 gX_Agent_ChannelUpdate(gX_I0);
//[ai: idea=GX-I338] returns nonzero when a stdio channel stdout write failed.
gX_I32 gX_Agent_ChannelStop(gX_I0);

#ifdef __cplusplus
}
#endif

#endif //GX_LEAN_RELEASE

#endif //GX_AGENT_PROTOCOL_H
