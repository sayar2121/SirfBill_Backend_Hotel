from .database import Base, engine, get_db, SessionLocal
from .user import User
from .otp import OTPStore
from .enums import *
from .service_plan import ServicePlan
from .restaurant_subscription import (
    SubscriptionPlan,
    TenantSubscription,
    SubscriptionPayment,
)
from .restaurant_outlet import RestaurantOutlet
from .shop import Shop
from .hardware import HardwareProduct, HardwareOrder

# Hotel Management (Consolidated Schema)
from .hotel_property import (
    HotelProperty,
    HotelBuilding,
    HotelRoomCategory,
    HotelRoom,
    HotelFloor,
    HotelRatePlan,
    HotelPricingRule,
    HotelPricingHistory,
)
from .hotel_guest import HotelGuest
from .hotel_reservation import (
    HotelReservation,
    HotelReservationRoom,
    HotelFolio,
    HotelFolioItem,
    HotelPayment,
)
from .hotel_reservation_sources import (
    HotelCorporate,
    HotelTravelAgent,
    HotelOTA,
    HotelGroupBooking,
    HotelReservationSourceType,
)
from .hotel_operations import (
    HotelHousekeepingTask,
    HotelLostAndFound,
    HotelRoomServiceOrder,
    HotelMaintenanceTicket,
    HotelHousekeepingLinen,
    HotelHousekeepingMinibar,
    HotelHousekeepingDamageReport,
    HotelHousekeepingNote,
)
from .hotel_staff import (
    HotelStaffMember,
    HotelStaffShift,
    HotelStaffAttendance,
    HotelStaffLeave,
    HotelStaffPayroll,
    HotelStaffAdvance,
    HotelStaffActivityLog,
)
from .hotel_finance import (
    HotelChartOfAccounts,
    HotelJournalEntry,
    HotelJournalLine,
    HotelBanquetHall,
    HotelBanquetPackage,
    HotelEventBooking,
    HotelEventPayment,
    HotelInventoryItem,
    HotelStockLedger,
    HotelVendor,
    HotelPurchaseOrder,
)
from .hotel_inventory import (
    HotelInventoryStore,
    HotelInventoryUnit,
    HotelInventoryCategory,
    HotelInventoryTransfer,
    HotelInventoryAdjustment,
    HotelInventoryBatch,
    HotelInventoryWastage,
    HotelInventoryAudit,
    HotelInventoryConsumption,
)
from .hotel_purchase import (
    HotelPurchaseRequisition,
    HotelPurchaseGRN,
    HotelPurchaseInvoice,
    HotelSupplierPayment,
    HotelPurchaseReturn,
)
from .hotel_property import HotelAmenity
