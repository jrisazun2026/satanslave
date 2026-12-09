#include "media.hpp"
#include <cstdio>
#include <cstring>

namespace bot::voice {

std::string shell_quote(const std::string& s) {
    std::string o = "'";
    for (char c : s) {
        if (c == '\'') o += "'\\''";
        else o += c;
    }
    return o + "'";
}

static std::string ffmpeg_input(const std::string& src, int seek) {
    if (src.empty() || src.size() > 4096 || src[0] == '-') throw std::invalid_argument("bad media source");
    for (unsigned char c : src)
        if (c < 0x20 || c == 0x7f) throw std::invalid_argument("bad media source");
    // Local Shruti downloads are the normal path. Do not throttle them with
    // -re: libntgcalls consumes the pipe at real-time pace and provides backpressure.
    std::string cmd = "ffmpeg -nostdin -hide_banner -loglevel warning -threads 2 ";
    bool net = src.rfind("http://", 0) == 0 || src.rfind("https://", 0) == 0;
    if (net) cmd += "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5 ";
    if (seek > 0) cmd += "-ss " + std::to_string(seek) + " ";
    return cmd + "-i " + shell_quote(src);
}

static double clamp_speed(double s) { return s < 0.5 ? 0.5 : s > 2.0 ? 2.0 : s; }
static std::string num(double v) { char b[32]; std::snprintf(b, sizeof b, "%.3f", v); return b; }

std::string build_ffmpeg_cmd(const std::string& src, int seek, double speed, int bass, int volume) {
    std::string cmd = ffmpeg_input(src, seek) + " -vn";
    speed = clamp_speed(speed);
    bass = bass < 0 ? 0 : bass > 100 ? 100 : bass;
    volume = volume < 1 ? 1 : volume > 10 ? 10 : volume;
    std::string af;
    if (speed != 1.0) af = "atempo=" + num(speed);
    if (bass > 0) {
        const double g = 4.0 + bass * 0.2;
        if (!af.empty()) af += ",";
        af += "bass=g=" + num(g) + ":f=100:w=0.8,equalizer=f=55:t=o:w=1.5:g=" + num(g / 2) + ",alimiter=limit=0.95";
    }
    if (!af.empty()) af += ",";
    af += "volume=" + num(volume / 10.0);
    cmd += " -af " + shell_quote(af + ",aresample=48000:async=1:first_pts=0");
    return cmd + " -map 0:a:0 -ac 2 -ar 48000 -f s16le -c:a pcm_s16le pipe:1";
}

std::string build_ffmpeg_video_cmd(const std::string& src, int seek, double speed) {
    const std::string w = std::to_string(kVideoWidth), h = std::to_string(kVideoHeight);
    speed = clamp_speed(speed);
    const std::string pts = speed != 1.0 ? "setpts=PTS/" + num(speed) + "," : "";
    return ffmpeg_input(src, seek) + " -an -map 0:v:0 -vf \"" + pts + "scale=" + w + ":" + h + ":force_original_aspect_ratio=decrease,pad=" + w + ":" + h +
           ":(ow-iw)/2:(oh-ih)/2,format=yuv420p\" -r " + std::to_string(kVideoFps) + " -f rawvideo pipe:1";
}

}  // namespace bot::voice
