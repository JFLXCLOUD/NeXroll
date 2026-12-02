import React from 'react';
import { NTH_WEEKDAY_OPTIONS, describeNthWeekdays } from '../utils/scheduleUtils';
import './WeekdayOfMonthFields.css';

const DAYS = [['monday', 'Mon'], ['tuesday', 'Tue'], ['wednesday', 'Wed'], ['thursday', 'Thu'],
  ['friday', 'Fri'], ['saturday', 'Sat'], ['sunday', 'Sun']];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const NTH_ORDER = value => (value === -1 ? 6 : value);
const capitalize = text => text.charAt(0).toUpperCase() + text.slice(1);

const toggle = (list, value) => (list.includes(value) ? list.filter(item => item !== value) : [...list, value]);

function ChipRow({ label, options, selected, onToggle }) {
  return <div className="nx-wom-row" role="group" aria-label={label}>
    <span className="nx-wom-label">{label}</span>
    <div className="nx-wom-chips">
      {options.map(({ value, text, name }) => {
        const on = selected.includes(value);
        return <button type="button" key={value} className={on ? 'on' : ''} aria-pressed={on}
          aria-label={name} onClick={() => onToggle(value)}>{text}</button>;
      })}
    </div>
  </div>;
}

/**
 * "The 2nd Sunday of May": which occurrence, which weekday and, for Yearly,
 * which month. Monthly passes `months` for the summary but picks them with
 * its own month grid, so it leaves out `onMonthsChange`.
 */
export default function WeekdayOfMonthFields({
  nthWeekdays = [], onNthChange, weekDays = [], onWeekDaysChange, months = [], onMonthsChange, yearly = false
}) {
  const positions = nthWeekdays.map(Number);
  const monthList = months.map(Number);
  const complete = positions.length > 0 && weekDays.length > 0 && (!yearly || monthList.length > 0);
  const summary = complete ? describeNthWeekdays({ nthWeekdays: positions, weekDays, months: monthList }) : '';
  const fifthNote = weekDays.length === 1
    ? `A month with no 5th ${capitalize(weekDays[0])} is skipped.`
    : 'A month without a 5th one is skipped.';
  return <div className="nx-wom">
    <ChipRow label="Which"
      options={NTH_WEEKDAY_OPTIONS.map(([value, text]) => ({ value, text, name: value === -1 ? 'Last' : text }))}
      selected={positions}
      onToggle={value => onNthChange(toggle(positions, value).sort((a, b) => NTH_ORDER(a) - NTH_ORDER(b)))} />
    <ChipRow label="Day"
      options={DAYS.map(([value, text]) => ({ value, text, name: capitalize(value) }))}
      selected={weekDays}
      onToggle={value => {
        const next = toggle(weekDays, value);
        onWeekDaysChange(DAYS.map(([day]) => day).filter(day => next.includes(day)));
      }} />
    {onMonthsChange && <ChipRow label="Month"
      options={MONTHS.map((text, index) => ({ value: index + 1, text }))}
      selected={monthList}
      onToggle={value => onMonthsChange(toggle(monthList, value).sort((a, b) => a - b))} />}
    <p className="nx-wom-summary" aria-live="polite">
      {summary
        ? `Runs ${yearly ? 'every year ' : ''}on ${summary}.`
        : `Pick which one, a day${onMonthsChange ? ' and a month' : ''}: for example the 2nd Sunday${yearly ? ' of May' : ''}.`}
    </p>
    {positions.includes(5) && <p className="nx-wom-note">{fifthNote} Pick Last for the final one in every month.</p>}
  </div>;
}
