export interface Employee {
  id: number;
  employee_id: string;
  name: string;
  mobile: string;
  alternate_contact: string;
  address: string;
  blood_group: string;
  date_of_joining: string;
  /** Joining day-of-month (1–31). Calendar strip is previous Nth → this Nth; next cycle starts the day after. */
  salary_cycle_start_day: number;
  designation: string;
  department: string;
  monthly_salary: string;
  salary_calculation_method: string;
  fixed_working_days: number | null;
  expected_check_in: string | null;
  expected_check_out: string | null;
  /** Grace minutes after expected check-in before counting late (0 = exact). */
  check_in_buffer_minutes: number;
  /** 5 late days → half day cut; 6 or more → one full day, unless this employee uses other counts. Off unless turned on in edit. */
  overall_late_penalty_enabled?: boolean;
  overall_late_half_days?: number;
  overall_late_full_days?: number;
  effective_check_in: string | null;
  effective_check_out: string | null;
  scheduled_hours: string;
  daily_rate_preview: string;
  hourly_rate_preview: string;
  profile_photo_url: string | null;
  mtshop_customer: number | null;
  mtshop_customer_name: string | null;
  mtshop_customer_phone: string | null;
  waba_group_links?: Array<{
    id: number;
    waba_group_id: number;
    name: string;
    group_link: string;
    tag: string;
    notify_on_checkin: boolean;
  }>;
  status: 'ACTIVE' | 'INACTIVE';
  notes: string;
}

export interface MtshopCustomerOption {
  id: number;
  name: string;
  phone: string;
  linked_employee_id: number | null;
}

export interface Attendance {
  id: number;
  employee: number;
  employee_name: string;
  employee_code: string;
  date: string;
  status: string;
  check_in_time: string | null;
  check_out_time: string | null;
  photo_url: string | null;
  check_out_photo_url: string | null;
  latitude: string;
  longitude: string;
  location_accuracy: string;
  location_captured_at: string;
  remarks: string;
  minutes_late: number;
  is_late: boolean;
  worked_minutes: number;
  payable_minutes: number;
  worked_hours: string;
  payable_hours: string;
  rule_penalty_applied: boolean;
  rule_remarks: string;
  expected_check_in: string | null;
  expected_check_out: string | null;
  attendance_method?: 'MANUAL' | 'CAMERA' | 'HARDWARE' | string;
}

export interface AttendanceDevice {
  id: number;
  serial_number: string;
  device_name: string;
  ip_address: string | null;
  status: string;
  is_active: boolean;
  last_seen_at: string | null;
  last_attendance_at: string | null;
  firmware_version: string;
}

export interface DeviceUserMapping {
  id: number;
  device: number;
  device_serial: string;
  device_user_id: string;
  employee_id: string;
  employee_name: string;
  is_active: boolean;
  pending_commands: number;
  created_at: string;
  updated_at: string;
}

export interface DeviceCommand {
  id: number;
  device: number;
  command_text: string;
  status: string;
  purpose: string;
  related_employee_id: string;
  related_pin: string;
  result_code: string;
  sent_at: string | null;
  acked_at: string | null;
  created_at: string;
}

export interface AttendanceRule {
  id: number;
  employee: number;
  rule_type: 'CONSECUTIVE_LATE';
  is_active: boolean;
  late_threshold_minutes: number;
  consecutive_late_days: number;
}

export interface LeaveRecord {
  id: number;
  employee: number;
  employee_name: string;
  employee_code: string;
  leave_type: 'PAID' | 'UNPAID';
  start_date: string;
  end_date: string;
  days: number;
  reason: string;
  remarks: string;
  status: string;
}

export interface SalaryAdvance {
  id: number;
  employee: number;
  employee_name: string;
  employee_code: string;
  date: string;
  amount: string;
  reason: string;
  remarks: string;
  payment_mode?: string;
  status: 'ACTIVE' | 'VOID' | 'PAID' | string;
  source: 'MANUAL' | 'MTSHOP' | string;
  source_invoice_number: string;
  source_invoice_id?: number | null;
}

export interface SalaryRecord {
  id: number;
  employee: number;
  employee_name: string;
  employee_code: string;
  year: number;
  month: number;
  gross_salary: string;
  present_days: string;
  absent_days: string;
  paid_leave_days: string;
  unpaid_leave_days: string;
  half_days: string;
  holiday_days: string;
  unmarked_days: string;
  leave_deduction: string;
  other_deductions: string;
  allowances: string;
  total_advances: string;
  net_salary: string;
  calculation_method: string;
  divisor_days: number;
  daily_salary: string;
  hourly_rate?: string;
  earned_salary?: string;
  scheduled_hours?: string;
  status: 'DRAFT' | 'FINALIZED';
  payment_status: string;
  breakdown: Record<string, unknown>;
  total_paid: string;
  remaining: string;
  finalized_at: string | null;
  payments?: SalaryPayment[];
}

export interface SalaryPayment {
  id: number;
  employee: number;
  salary_record: number;
  employee_name: string;
  payment_date: string;
  amount: string;
  payment_mode: string;
  reference_number: string;
  remarks: string;
  status: string;
}

export interface SalaryBookSettings {
  salary_calculation_method: 'CALENDAR_DAYS' | 'FIXED_WORKING_DAYS';
  fixed_working_days: number;
  max_gps_accuracy_meters: number;
  office_latitude: string | number;
  office_longitude: string | number;
  geofence_radius_meters: number;
  attendance_capture_mode: 'HARDWARE' | 'GEO' | 'MANUAL';
  require_gps: boolean;
  require_photo: boolean;
  require_checkout_gps_photo: boolean;
  default_check_in: string;
  default_check_out: string;
  machine_time_delta_minutes: number;
  machine_time_delta_locked?: boolean;
  shop_name: string;
  shop_tagline: string;
  shop_logo_url: string | null;
}

export interface GpsFix {
  latitude: number;
  longitude: number;
  accuracy: number;
  capturedAt: string;
}

export interface Paginated<T> {
  count: number;
  page: number;
  page_size: number;
  results: T[];
  total_active?: string;
  total_paid?: string;
  employee_id?: number;
  employee_name?: string;
  employee_code?: string;
  salary_cycle_start_day?: number;
  period_start?: string | null;
  period_end?: string | null;
  period_end_marker?: string | null;
}

export interface CalendarDayCell {
  id?: number;
  status: string | null;
  check_in_time?: string | null;
  check_out_time?: string | null;
  minutes_late?: number;
  is_late?: boolean;
  minutes_early?: number;
  is_early?: boolean;
  rule_penalty_applied?: boolean;
  in_cycle?: boolean;
  /** Last day of the cycle strip (e.g. next 14th). */
  is_cycle_end_marker?: boolean;
}

export interface CalendarEmployee {
  id: number;
  name: string;
  employee_id: string;
  date_of_joining?: string | null;
  salary_cycle_start_day?: number;
  period_start?: string;
  period_end?: string;
  period_end_marker?: string;
  period_year?: number;
  period_month?: number;
  days: Record<string, CalendarDayCell>;
  cycle_days?: Record<string, CalendarDayCell>;
  counts: {
    PRESENT: number;
    ABSENT: number;
    HALF_DAY: number;
    PAID_LEAVE: number;
    UNPAID_LEAVE: number;
    HOLIDAY: number;
    unmarked: number;
  };
  salary_generated?: string;
  taken?: string;
  net_salary?: string;
  salary_slip?: SalarySlip | null;
}

export interface SalarySlipLine {
  date: string | null;
  date_label: string;
  kind: string;
  description: string;
  minutes: number;
  amount: string;
}

export interface SalarySlip {
  lines: SalarySlipLine[];
  total_less: string;
  monthly_salary: string;
  daily_salary: string;
  total_salary: string;
  time_less: string;
  taken_less: string;
  salary_generated: string;
  final_payable: string;
  period_open: boolean;
  fresh_cycle: boolean;
  late_days: number;
  overall_late_penalty_enabled: boolean;
  overall_late_half_days: number;
  overall_late_full_days: number;
}

export interface CalendarKpis {
  employees: number;
  present: number;
  absent: number;
  half_day: number;
  paid_leave: number;
  unpaid_leave: number;
  holiday: number;
  unmarked: number;
  out?: number;
  attendance_rate: string;
}

export interface CalendarTodayKpis {
  total_employees: number;
  present: number;
  absent: number;
  half_day: number;
  paid_leave: number;
  unpaid_leave: number;
  holiday: number;
  unmarked: number;
  out?: number;
}

export interface CalendarResponse {
  year: number;
  month: number;
  days_in_month: number;
  period_start?: string;
  period_end?: string;
  period_end_marker?: string;
  salary_cycle_start_day?: number;
  today: string;
  view: 'admin' | 'employee';
  kpis: CalendarKpis;
  today_kpis?: CalendarTodayKpis;
  employees: CalendarEmployee[];
}

export interface DashboardLiveUnmarked {
  id: number;
  name: string;
  employee_id: string;
}

export interface DashboardResponse {
  greeting: string;
  today: string;
  today_attendance: {
    present: number;
    absent: number;
    paid_leave: number;
    unpaid_leave: number;
    half_day: number;
    holiday: number;
    unmarked: number;
    out?: number;
  };
  live: {
    updated_at: string;
    marked: Attendance[];
    unmarked: DashboardLiveUnmarked[];
  };
  month: {
    year: number;
    month: number;
    total_employees: number;
    monthly_payroll: string;
    advances: string;
    salary_pending: string;
  };
}
