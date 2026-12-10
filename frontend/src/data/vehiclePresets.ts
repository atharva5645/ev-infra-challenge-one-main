export type VehiclePreset = {
  id: string
  label: string
  vehicleClass: '2W' | '3W' | '4W'
  batteryKwh: number
  consumptionWhPerKm: number
  maxChargeKw: number
  connector: string
}

export const VEHICLE_PRESETS: VehiclePreset[] = [
  { id: 'nexon-ev-45', label: 'Tata Nexon.ev 45 (4W)', vehicleClass: '4W', batteryKwh: 45, consumptionWhPerKm: 145, maxChargeKw: 60, connector: 'CCS2' },
  { id: 'tiago-ev-lr', label: 'Tata Tiago.ev LR (4W)', vehicleClass: '4W', batteryKwh: 24, consumptionWhPerKm: 125, maxChargeKw: 30, connector: 'CCS2' },
  { id: 'mg-zs-ev', label: 'MG ZS EV (4W)', vehicleClass: '4W', batteryKwh: 50.3, consumptionWhPerKm: 155, maxChargeKw: 76, connector: 'CCS2' },
  { id: 'byd-atto-3', label: 'BYD Atto 3 (4W)', vehicleClass: '4W', batteryKwh: 60.5, consumptionWhPerKm: 165, maxChargeKw: 88, connector: 'CCS2' },
  { id: 'xuv400-el', label: 'Mahindra XUV400 EL (4W)', vehicleClass: '4W', batteryKwh: 39.4, consumptionWhPerKm: 150, maxChargeKw: 50, connector: 'CCS2' },
  { id: 'ather-450x', label: 'Ather 450X 3.7 (2W)', vehicleClass: '2W', batteryKwh: 3.7, consumptionWhPerKm: 35, maxChargeKw: 3.3, connector: 'LEV AC' },
  { id: 'ola-s1-pro', label: 'Ola S1 Pro Gen 2 (2W)', vehicleClass: '2W', batteryKwh: 4.0, consumptionWhPerKm: 33, maxChargeKw: 3.0, connector: 'LEV DC' },
  { id: 'tvs-iqube-st', label: 'TVS iQube ST (2W)', vehicleClass: '2W', batteryKwh: 5.1, consumptionWhPerKm: 36, maxChargeKw: 1.5, connector: 'LEV AC' },
  { id: 'mahindra-treo', label: 'Mahindra Treo (3W)', vehicleClass: '3W', batteryKwh: 7.4, consumptionWhPerKm: 65, maxChargeKw: 3.3, connector: 'Bharat AC-001' },
]

export const CONNECTOR_OPTIONS = [
  'Any',
  'CCS2',
  'Type 2',
  'CHAdeMO',
  'Bharat DC-001',
  'Bharat AC-001',
  'LEV DC',
  'LEV AC',
  'GB/T',
] as const
