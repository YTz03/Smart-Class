# Student Name: David Peretz
# Student ID: 100000004
# Group homework partner: Eve Sharon


class ShoppingCart:
    def __init__(self):
        self.items = []

    def add_item(self, name: str, price: float, qty: int = 1) -> None:
        if price < 0 or qty <= 0:
            raise ValueError("Price must be >= 0 and qty > 0.")
        self.items.append((name, float(price), int(qty)))

    def subtotal(self) -> float:
        return sum(p * q for _, p, q in self.items)

    def apply_discount(self, percent: float) -> float:
        if not (0 <= percent <= 100):
            raise ValueError("Invalid discount.")
        return self.subtotal() * (1 - percent / 100.0)

    def total(self, discount_percent: float = 0.0, tax_rate: float = 0.17) -> float:
        return round(self.apply_discount(discount_percent) * (1 + tax_rate), 2)
