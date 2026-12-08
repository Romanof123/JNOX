#version 450
layout(push_constant) uniform DrawColor { vec4 rgba; } draw_color;
layout(location=0) out vec4 pixel;
void main() {
    pixel = draw_color.rgba;
}
