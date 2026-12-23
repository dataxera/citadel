// SPDX-FileCopyrightText: Copyright © 2026 Mohd Izhar Firdaus Bin Ismail
// SPDX-License-Identifier: AGPLv3+

import React, { useMemo, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { cn } from '../utils/cn';

const DEFAULT_PAGE_SIZE_OPTIONS = [10, 20, 50, 100];

/**
 * Application-wide reusable DataTable modeled on Citadel's Persistent Volume Claims table:
 * - Optional card header with icon badge, title (+ row count), subtitle, and right-side actions/tabs
 * - Consistent `dxc-table` typography (uppercase `dxc-table-th`, `py-3 px-4 text-xs` body cells)
 * - Optional built-in pagination bar (`Showing X–Y of Z`, `Rows per page`, `Prev / Page / Next`)
 */
const DataTable = ({
    id,
    title,
    subtitle,
    icon = null,
    iconClassName = 'bg-indigo-500/10 text-indigo-600 dark:text-indigo-400',
    showCount = false,
    headerTabs = null,
    headerActions = null,
    columns,
    rows = [],
    rowKey = (row, idx) => row?.id ?? idx,
    getRowProps,
    emptyMessage = 'No records found.',
    emptyVariant = 'row',
    bordered = true,
    paginated = false,
    defaultPageSize = 10,
    pageSizeOptions = DEFAULT_PAGE_SIZE_OPTIONS,
    footer = null,
    className,
    tableClassName,
    bodyClassName,
    children = null,
}) => {
    const [pageSize, setPageSize] = useState(defaultPageSize);
    const [page, setPage] = useState(1);

    const totalRows = rows?.length || 0;
    const isEmpty = totalRows === 0;
    const totalPages = Math.max(1, Math.ceil(totalRows / pageSize));
    const currentPage = Math.min(page, totalPages);
    const startIndex = (currentPage - 1) * pageSize;
    const endIndex = Math.min(startIndex + pageSize, totalRows);

    const visibleRows = useMemo(() => {
        if (!paginated) return rows || [];
        return (rows || []).slice(startIndex, startIndex + pageSize);
    }, [paginated, rows, startIndex, pageSize]);

    const handlePageSizeChange = (event) => {
        setPageSize(Number(event.target.value));
        setPage(1);
    };

    const hasHeader = Boolean(title || subtitle || icon || (headerTabs && headerTabs.length > 0) || headerActions);

    const paginationBar = paginated && !isEmpty ? (
        <div
            id={id ? `${id}-pagination-bar` : undefined}
            className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 border-t border-slate-200 dark:border-slate-800 text-xs text-slate-500 dark:text-slate-400"
        >
            <div className="flex flex-wrap items-center gap-3">
                <span>
                    Showing{' '}
                    <span className="font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                        {startIndex + 1}
                    </span>
                    –
                    <span className="font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                        {endIndex}
                    </span>{' '}
                    of{' '}
                    <span className="font-semibold text-slate-700 dark:text-slate-200 tabular-nums">
                        {totalRows}
                    </span>
                </span>
                <label
                    htmlFor={id ? `${id}-page-size-select` : undefined}
                    className="inline-flex items-center gap-1.5"
                >
                    <span>Rows per page:</span>
                    <select
                        id={id ? `${id}-page-size-select` : undefined}
                        value={pageSize}
                        onChange={handlePageSizeChange}
                        className="rounded-md border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-900 px-2 py-1 text-xs font-semibold text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-indigo-500/40"
                    >
                        {pageSizeOptions.map((size) => (
                            <option key={size} value={size}>
                                {size}
                            </option>
                        ))}
                    </select>
                </label>
            </div>
            <div className="flex items-center gap-2">
                <button
                    id={id ? `${id}-page-prev-btn` : undefined}
                    type="button"
                    disabled={currentPage <= 1}
                    onClick={() => setPage((p) => Math.max(1, p - 1))}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-300 dark:border-slate-700 font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                    <ChevronLeft size={13} /> Prev
                </button>
                <span className="tabular-nums text-slate-600 dark:text-slate-300">
                    Page <span className="font-semibold">{currentPage}</span> / {totalPages}
                </span>
                <button
                    id={id ? `${id}-page-next-btn` : undefined}
                    type="button"
                    disabled={currentPage >= totalPages}
                    onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-300 dark:border-slate-700 font-semibold text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
                >
                    Next <ChevronRight size={13} />
                </button>
            </div>
        </div>
    ) : null;

    if (isEmpty && emptyVariant === 'inline' && !hasHeader) {
        return (
            <div className={className}>
                <p className="text-sm text-slate-500 dark:text-slate-400">
                    {emptyMessage}
                </p>
                {footer}
            </div>
        );
    }

    const headerBar = hasHeader ? (
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3.5 border-b border-slate-200 dark:border-slate-800">
            <div className="flex items-center gap-3 min-w-0">
                {icon && (
                    <div
                        className={cn(
                            'flex h-8 w-8 shrink-0 items-center justify-center rounded-lg',
                            iconClassName
                        )}
                    >
                        {icon}
                    </div>
                )}
                <div className="min-w-0">
                    {title && (
                        <div className="text-sm font-bold text-slate-900 dark:text-white truncate">
                            {title}
                            {showCount ? ` (${totalRows})` : ''}
                        </div>
                    )}
                    {subtitle && (
                        <div className="text-xs text-slate-500 dark:text-slate-400 truncate mt-0.5">
                            {subtitle}
                        </div>
                    )}
                </div>
            </div>
            {(headerTabs?.length > 0 || headerActions) && (
                <div className="flex flex-wrap items-center gap-2">
                    {headerActions}
                    {headerTabs?.length > 0 && (
                        <div className="inline-flex rounded-lg p-0.5 bg-slate-200/70 dark:bg-slate-800/80 border border-slate-300/60 dark:border-slate-700/60">
                            {headerTabs.map((tab) => (
                                <button
                                    key={tab.id || tab.label}
                                    id={tab.id}
                                    type="button"
                                    onClick={tab.onClick}
                                    className={cn(
                                        'min-h-[30px] px-2.5 py-1 rounded-md text-xs font-semibold flex items-center gap-1.5 transition-all whitespace-nowrap',
                                        tab.active
                                            ? 'bg-white dark:bg-slate-900 text-slate-900 dark:text-white shadow-sm'
                                            : 'text-slate-500 hover:text-slate-700 dark:hover:text-slate-300',
                                        tab.className
                                    )}
                                >
                                    {tab.icon}
                                    <span>
                                        {tab.label}
                                        {typeof tab.count === 'number' ? ` (${tab.count})` : ''}
                                    </span>
                                </button>
                            ))}
                        </div>
                    )}
                </div>
            )}
        </div>
    ) : null;

    const tableElement = (
        <div className="overflow-x-auto">
            <table id={id} className={cn('dxc-table', tableClassName)}>
                <thead>
                    <tr>
                        {columns.map((col) => (
                            <th
                                key={col.key}
                                className={cn(
                                    'dxc-table-th whitespace-nowrap',
                                    col.align === 'right' && 'text-right',
                                    col.headerClassName
                                )}
                            >
                                {col.label}
                            </th>
                        ))}
                    </tr>
                </thead>
                <tbody>
                    {isEmpty ? (
                        <tr>
                            <td
                                colSpan={columns.length}
                                className="py-8 px-4 text-center text-xs text-slate-500 dark:text-slate-400"
                            >
                                {emptyMessage}
                            </td>
                        </tr>
                    ) : (
                        visibleRows.map((row, idx) => {
                            const absoluteIdx = startIndex + idx;
                            const extraProps = getRowProps ? getRowProps(row, absoluteIdx) : {};
                            const { className: extraRowClass, ...restRowProps } = extraProps || {};
                            return (
                                <tr
                                    key={rowKey(row, absoluteIdx)}
                                    className={cn('dxc-table-tr', extraRowClass)}
                                    {...restRowProps}
                                >
                                    {columns.map((col) => (
                                        <td
                                            key={col.key}
                                            className={cn(
                                                'py-3 px-4 text-xs text-slate-600 dark:text-slate-300 align-middle',
                                                col.mono && 'font-mono',
                                                col.nowrap && 'whitespace-nowrap',
                                                col.align === 'right' && 'text-right whitespace-nowrap',
                                                col.className
                                            )}
                                        >
                                            {col.render ? col.render(row, absoluteIdx) : (row[col.key] ?? '—')}
                                        </td>
                                    ))}
                                </tr>
                            );
                        })
                    )}
                </tbody>
            </table>
        </div>
    );

    const bodyContent = children ? (
        <div className={cn('p-4', bodyClassName)}>{children}</div>
    ) : (
        <>
            {tableElement}
            {paginationBar}
            {footer}
        </>
    );

    if (!bordered) {
        return (
            <div className={className}>
                {headerBar}
                {bodyContent}
            </div>
        );
    }

    return (
        <div
            className={cn(
                'overflow-hidden rounded-2xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-[#11141a]',
                className
            )}
        >
            {headerBar}
            {bodyContent}
        </div>
    );
};

export default DataTable;
