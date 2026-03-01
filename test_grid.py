def compute_grid(W, H, max_total=120):
    # Try all possible cols from 10 down to 1
    best_cols, best_rows = 10, max(1, round(10 * H / W))
    
    for c in range(10, 0, -1):
        r = max(1, round(c * H / W))
        if c * r <= max_total:
            return c, r
            
    return 1, 1

print("9:16 ->", compute_grid(9, 16))
print("10:16 ->", compute_grid(10, 16))
print("1:1 ->", compute_grid(10, 10))
print("21:9 ->", compute_grid(21, 9))
