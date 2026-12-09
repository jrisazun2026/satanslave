#include "voice/assistant.hpp"
#include <cstdlib>
#include <iostream>
#include <mutex>
#include <string>

using nlohmann::json;

namespace {
std::mutex output_mutex;

void emit(const json& value) {
    std::lock_guard<std::mutex> lock(output_mutex);
    std::cout << value.dump() << std::endl;
}

std::string env(const char* key, const std::string& fallback = "") {
    const char* value = std::getenv(key);
    return value && *value ? value : fallback;
}
}

int main() {
    const std::string session = env("STRING_SESSION", env("SESSION"));
    if (session.empty()) {
        emit({{"event", "fatal"}, {"error", "STRING_SESSION is not configured"}});
        return 2;
    }

    bot::voice::AssistantOptions options;
    options.sessions.push_back(session);
    options.session_type = env("MUSIC_SESSION_TYPE", "pyrogram");
    options.tl_dir = "music/telegram_schema";

    bot::voice::AssistantManager manager(std::move(options));
    manager.on_stream_end = [](int, bot::i64 chat) {
        emit({{"event", "stream_end"}, {"chat_id", chat}});
    };
    manager.on_chat_closed = [](int, bot::i64 chat) {
        emit({{"event", "connection_lost"}, {"chat_id", chat}});
    };

    std::string error;
    if (!manager.start(&error)) {
        emit({{"event", "fatal"}, {"error", error}});
        return 3;
    }

    emit({{"event", "ready"}, {"assistant_count", manager.count()}});

    std::string line;
    while (std::getline(std::cin, line)) {
        json request;
        try {
            request = json::parse(line);
            const auto id = request.value("id", 0LL);
            const std::string action = request.value("action", "");
            json result;

            if (action == "play") {
                result = manager.call(1, "/play", {
                    {"chat_id", request.value("chat_id", 0LL)},
                    {"url", request.value("url", "")},
                    {"video", request.value("video", false)},
                    {"seek", request.value("seek", 0)},
                    {"speed", request.value("speed", 1.0)},
                    {"peer", request.value("peer", 0LL)},
                    {"bass", request.value("bass", 0)},
                    {"volume", request.value("volume", 10)}
                });
            } else if (action == "position") {
                result = manager.call(1, "/position", {{"chat_id", request.value("chat_id", 0LL)}});
            } else if (action == "pause" || action == "resume" || action == "leave") {
                const std::string path = action == "leave" ? "/leave" : "/" + action;
                result = manager.call(1, path, {{"chat_id", request.value("chat_id", 0LL)}});
            } else if (action == "status") {
                result = manager.status(1);
            } else if (action == "shutdown") {
                emit({{"id", id}, {"ok", true}});
                break;
            } else {
                result = {{"ok", false}, {"error", "UNKNOWN_ACTION"}};
            }

            emit({{"id", id}, {"ok", result.value("ok", false)}, {"result", result}});
        } catch (const std::exception& error) {
            const auto id = request.is_object() ? request.value("id", 0LL) : 0LL;
            emit({{"id", id}, {"ok", false}, {"error", error.what()}});
        }
    }

    manager.stop();
    return 0;
}
