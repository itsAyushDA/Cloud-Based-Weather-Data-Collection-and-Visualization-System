"""Dataset API endpoints for querying historical Italy weather data."""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from dataset_service import (
    compute_stats,
    filter_dataset,
    get_dataset,
    monthly_averages,
    yearly_averages,
)

dataset_bp = Blueprint("dataset", __name__, url_prefix="/api/dataset")


def _get_int_param(name: str) -> int | None:
    val = request.args.get(name)
    if val is None:
        return None
    try:
        return int(val)
    except ValueError:
        return None


@dataset_bp.get("/")
def dataset_overview():
    """Return full dataset overview with summary statistics."""
    data = get_dataset()
    stats = compute_stats(data)
    return jsonify({
        "success": True,
        "data": {
            "description": "Historical daily weather data for Italy (2000-2023)",
            "total_records": len(data),
            "statistics": stats,
        },
    })


@dataset_bp.get("/records")
def dataset_records():
    """Return filtered dataset records with pagination."""
    data = get_dataset()

    year = _get_int_param("year")
    month = _get_int_param("month")
    start_date = request.args.get("start_date")
    end_date = request.args.get("end_date")
    page = max(1, _get_int_param("page") or 1)
    per_page = min(100, max(1, _get_int_param("per_page") or 30))

    filtered = filter_dataset(data, year=year, month=month, start_date=start_date, end_date=end_date)

    total = len(filtered)
    start = (page - 1) * per_page
    end = start + per_page
    page_data = filtered[start:end]

    return jsonify({
        "success": True,
        "data": {
            "records": page_data,
            "pagination": {
                "page": page,
                "per_page": per_page,
                "total_records": total,
                "total_pages": (total + per_page - 1) // per_page if per_page else 0,
            },
            "filters_applied": {
                "year": year,
                "month": month,
                "start_date": start_date,
                "end_date": end_date,
            },
        },
    })


@dataset_bp.get("/stats")
def dataset_stats():
    """Return computed statistics, optionally filtered by year/month/date range."""
    data = get_dataset()

    year = _get_int_param("year")
    month = _get_int_param("month")
    start_date = request.args.get("start_date")
    end_date = request.args.get("end_date")

    filtered = filter_dataset(data, year=year, month=month, start_date=start_date, end_date=end_date)
    stats = compute_stats(filtered)

    return jsonify({
        "success": True,
        "data": {
            "statistics": stats,
            "filters_applied": {
                "year": year,
                "month": month,
                "start_date": start_date,
                "end_date": end_date,
            },
        },
    })


@dataset_bp.get("/monthly")
def dataset_monthly():
    """Return monthly average aggregations (optionally filtered by year)."""
    data = get_dataset()
    year = _get_int_param("year")

    if year is not None:
        data = filter_dataset(data, year=year)

    result = monthly_averages(data)
    return jsonify({
        "success": True,
        "data": {
            "monthly_averages": result,
            "year_filter": year,
        },
    })


@dataset_bp.get("/yearly")
def dataset_yearly():
    """Return yearly average aggregations."""
    data = get_dataset()
    result = yearly_averages(data)
    return jsonify({
        "success": True,
        "data": {
            "yearly_averages": result,
        },
    })
