speed = 10;

def calc_boost(base, bonus):
    return base + bonus;

CREATE AF move(direction, speed):
    "move" = arg("двигать объект в направлении", direction);
    "speed" = arg("со скоростью", speed);
    print("move end");

CREATE AC hold-down(key):
    "hold-down" = arg("зажата ли клавиша", key);

CALL AC hold-down("W"):
    direction = Vec2{0.0, -1.0};
    final_speed = calc_boost(speed, 5);
    CALL AF move(direction, final_speed);
