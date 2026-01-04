"""
Analytics module for SmartSpend
Contains business logic for spending analysis and health scoring.
This is the "intelligence" layer that differentiates SmartSpend from basic trackers.
"""
from datetime import datetime, timedelta
from typing import Dict, List, Tuple
from collections import defaultdict
import sqlite3

def calculate_summary(conn: sqlite3.Connection) -> Dict:
    """
    Calculates high-level spending summary.
    Returns total spent, average daily spend, and highest category.
    """
    cursor = conn.cursor()
    
    # Get current month's expenses
    today = datetime.now()
    first_day = today.replace(day=1).strftime('%Y-%m-%d')
    last_day = today.strftime('%Y-%m-%d')
    
    cursor.execute('''
        SELECT SUM(amount) as total, COUNT(*) as count
        FROM expenses
        WHERE date >= ? AND date <= ?
    ''', (first_day, last_day))
    
    result = cursor.fetchone()
    total_spent = result['total'] or 0.0
    expense_count = result['count'] or 0
    
    # Calculate average daily spend
    days_in_month = today.day
    average_daily_spend = total_spent / days_in_month if days_in_month > 0 else 0.0
    
    # Find highest spending category
    cursor.execute('''
        SELECT category, SUM(amount) as total
        FROM expenses
        WHERE date >= ? AND date <= ?
        GROUP BY category
        ORDER BY total DESC
        LIMIT 1
    ''', (first_day, last_day))
    
    highest_category_row = cursor.fetchone()
    highest_category = highest_category_row['category'] if highest_category_row else None
    highest_category_amount = highest_category_row['total'] if highest_category_row else 0.0
    
    return {
        'total_spent': round(total_spent, 2),
        'average_daily_spend': round(average_daily_spend, 2),
        'highest_category': highest_category,
        'highest_category_amount': round(highest_category_amount, 2) if highest_category_amount else 0.0,
        'expense_count': expense_count
    }

def calculate_category_breakdown(conn: sqlite3.Connection) -> Dict:
    """
    Calculates spending breakdown by category.
    Returns category totals and percentages.
    """
    cursor = conn.cursor()
    
    # Get current month's expenses
    today = datetime.now()
    first_day = today.replace(day=1).strftime('%Y-%m-%d')
    last_day = today.strftime('%Y-%m-%d')
    
    cursor.execute('''
        SELECT category, SUM(amount) as total, COUNT(*) as count
        FROM expenses
        WHERE date >= ? AND date <= ?
        GROUP BY category
        ORDER BY total DESC
    ''', (first_day, last_day))
    
    categories = []
    total_all = 0.0
    
    for row in cursor.fetchall():
        total = row['total'] or 0.0
        total_all += total
        categories.append({
            'category': row['category'],
            'total': round(total, 2),
            'count': row['count'],
            'percentage': 0.0  # Will calculate after we have total_all
        })
    
    # Calculate percentages
    if total_all > 0:
        for cat in categories:
            cat['percentage'] = round((cat['total'] / total_all) * 100, 1)
    
    return {
        'categories': categories,
        'total': round(total_all, 2)
    }

def calculate_spending_health(conn: sqlite3.Connection) -> Dict:
    """
    Calculates spending health score (0-100) with explainable logic.
    
    Health score factors:
    1. Category balance (40 points) - No single category dominates
    2. Spending consistency (30 points) - Regular, predictable spending
    3. Monthly trend (30 points) - Current month vs previous month
    
    Returns score, breakdown, and plain English insights.
    """
    cursor = conn.cursor()
    today = datetime.now()
    
    # Current month data
    current_first = today.replace(day=1).strftime('%Y-%m-%d')
    current_last = today.strftime('%Y-%m-%d')
    
    # Previous month data - calculate first day of current month, then subtract 1 day
    current_month_first = today.replace(day=1)
    prev_month_last = current_month_first - timedelta(days=1)
    prev_month_first = prev_month_last.replace(day=1)
    
    prev_first = prev_month_first.strftime('%Y-%m-%d')
    prev_last = prev_month_last.strftime('%Y-%m-%d')
    
    # Get current month category totals
    cursor.execute('''
        SELECT category, SUM(amount) as total
        FROM expenses
        WHERE date >= ? AND date <= ?
        GROUP BY category
    ''', (current_first, current_last))
    
    current_categories = {row['category']: row['total'] or 0.0 for row in cursor.fetchall()}
    current_total = sum(current_categories.values())
    
    # Get previous month total
    cursor.execute('''
        SELECT SUM(amount) as total
        FROM expenses
        WHERE date >= ? AND date <= ?
    ''', (prev_first, prev_last))
    
    prev_result = cursor.fetchone()
    prev_total = prev_result['total'] or 0.0
    
    # Factor 1: Category Balance (40 points)
    # Penalize if any single category is > 50% of total spending
    category_balance_score = 40.0
    dominant_category = None
    dominant_percentage = 0.0
    
    if current_total > 0:
        for category, amount in current_categories.items():
            percentage = (amount / current_total) * 100
            if percentage > dominant_percentage:
                dominant_percentage = percentage
                dominant_category = category
            
            # If any category > 50%, reduce score
            if percentage > 50:
                category_balance_score = max(0, 40 - (percentage - 50) * 0.8)
            elif percentage > 40:
                category_balance_score = max(20, category_balance_score - (percentage - 40) * 0.5)
    
    # Factor 2: Spending Consistency (30 points)
    # Check if expenses are spread across the month (not all in one week)
    cursor.execute('''
        SELECT date, SUM(amount) as daily_total
        FROM expenses
        WHERE date >= ? AND date <= ?
        GROUP BY date
        ORDER BY date
    ''', (current_first, current_last))
    
    daily_spending = [row['daily_total'] or 0.0 for row in cursor.fetchall()]
    consistency_score = 30.0
    
    if len(daily_spending) > 0:
        # Calculate coefficient of variation (lower is better)
        if len(daily_spending) > 1:
            mean = sum(daily_spending) / len(daily_spending)
            variance = sum((x - mean) ** 2 for x in daily_spending) / len(daily_spending)
            std_dev = variance ** 0.5
            cv = (std_dev / mean) if mean > 0 else 0
            
            # High variation (spending spikes) reduces score
            if cv > 1.5:
                consistency_score = max(0, 30 - (cv - 1.5) * 10)
            elif cv > 1.0:
                consistency_score = max(15, 30 - (cv - 1.0) * 5)
        else:
            # Only one day of spending - not consistent
            consistency_score = 15.0
    
    # Factor 3: Monthly Trend (30 points)
    # Compare current month to previous month
    trend_score = 30.0
    trend_direction = "stable"
    trend_percentage = 0.0
    
    if prev_total > 0 and current_total > 0:
        # Calculate how much of the month has passed
        days_passed = today.day
        # Calculate last day of current month
        if today.month == 12:
            next_month_first = today.replace(year=today.year + 1, month=1, day=1)
        else:
            next_month_first = today.replace(month=today.month + 1, day=1)
        current_month_last = next_month_first - timedelta(days=1)
        days_in_current_month = current_month_last.day
        
        # Project current month spending
        projected_current = (current_total / days_passed) * days_in_current_month if days_passed > 0 else 0
        
        if projected_current > 0:
            change_percentage = ((projected_current - prev_total) / prev_total) * 100
            
            if change_percentage > 30:
                # Spending increased significantly
                trend_score = max(0, 30 - (change_percentage - 30) * 0.5)
                trend_direction = "increased significantly"
            elif change_percentage > 15:
                trend_score = max(15, 30 - (change_percentage - 15) * 0.3)
                trend_direction = "increased"
            elif change_percentage < -30:
                # Spending decreased significantly (could be good or bad)
                trend_score = 25  # Slight penalty for large changes (unpredictability)
                trend_direction = "decreased significantly"
            elif change_percentage < -15:
                trend_score = 28
                trend_direction = "decreased"
            else:
                trend_direction = "stable"
            
            trend_percentage = round(change_percentage, 1)
    elif current_total > 0 and prev_total == 0:
        # First month with data
        trend_score = 25
        trend_direction = "new tracking period"
    
    # Calculate total health score
    total_score = round(category_balance_score + consistency_score + trend_score, 1)
    total_score = max(0, min(100, total_score))  # Clamp between 0-100
    
    # Generate plain English insights
    insights = []
    
    if dominant_category and dominant_percentage > 50:
        insights.append(f"{dominant_category} spending is {dominant_percentage:.1f}% of total expenses. Consider diversifying spending across categories.")
    elif dominant_category and dominant_percentage > 40:
        insights.append(f"{dominant_category} is your largest expense category at {dominant_percentage:.1f}%.")
    
    if consistency_score < 20:
        insights.append("Spending patterns show high variability. Try to spread expenses more evenly throughout the month.")
    elif consistency_score > 25:
        insights.append("Your spending is consistent across the month, which is good for budgeting.")
    
    if trend_direction == "increased significantly":
        insights.append(f"Spending has increased by {trend_percentage:.1f}% compared to last month. Review if this aligns with your financial goals.")
    elif trend_direction == "decreased significantly":
        insights.append(f"Spending has decreased by {abs(trend_percentage):.1f}% compared to last month.")
    elif trend_direction == "stable":
        insights.append("Spending is stable compared to last month, indicating predictable financial behavior.")
    
    if total_score >= 80:
        insights.append("Overall, your spending health is excellent!")
    elif total_score >= 60:
        insights.append("Your spending health is good, with room for minor improvements.")
    elif total_score >= 40:
        insights.append("Your spending health needs attention. Focus on category balance and consistency.")
    else:
        insights.append("Your spending health requires significant improvement. Consider reviewing your budget and spending patterns.")
    
    return {
        'score': total_score,
        'breakdown': {
            'category_balance': round(category_balance_score, 1),
            'consistency': round(consistency_score, 1),
            'trend': round(trend_score, 1)
        },
        'insights': insights,
        'dominant_category': dominant_category,
        'dominant_percentage': round(dominant_percentage, 1) if dominant_category else 0.0,
        'trend_direction': trend_direction,
        'trend_percentage': trend_percentage,
        'current_month_total': round(current_total, 2),
        'previous_month_total': round(prev_total, 2)
    }

