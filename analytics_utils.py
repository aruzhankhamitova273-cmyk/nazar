def calculate_statistics(values):
    """Сандық деректердің жалпы статистикасын есептеу."""

    if not values:
        return {
            "count": 0,
            "average": 0,
            "maximum": 0,
            "minimum": 0
        }

    return {
        "count": len(values),
        "average": round(sum(values) / len(values), 2),
        "maximum": max(values),
        "minimum": min(values)
    }